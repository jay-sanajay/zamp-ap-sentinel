"""HTTP surface: upload -> SSE stream, HITL resolve with learned policy, metrics, LLM retry rules."""

import json
from decimal import Decimal as D

import httpx
import pytest


def _upload(client, path):
    r = client.post("/api/invoices/upload", files={"file": (path.name, path.read_bytes(), "application/pdf")})
    assert r.status_code == 202, r.text
    return r.json()["run_id"]


def _stream(client, run_id):
    events = []
    with client.stream("GET", f"/api/invoices/{run_id}/stream") as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        for line in r.iter_lines():
            if line.startswith("data:"):
                ev = json.loads(line[5:].strip())
                events.append(ev)
                if ev["type"] == "complete":
                    break
    return events


def test_upload_streams_six_stages(client, invoice_files):
    run_id = _upload(client, invoice_files / "01_happy_path_apex_PO-1001.pdf")
    events = _stream(client, run_id)
    finished = [e for e in events if e["type"] == "stage" and e["status"] != "RUNNING"]
    assert [e["stage_name"] for e in finished] == ["INGEST", "EXTRACT", "MATH_AUDIT", "VENDOR_DEDUP", "PO_MATCH", "DECISION"]
    assert events[-1]["status"] == "APPROVED"
    # replay after completion comes from the bus or DB and still ends in "complete"
    assert _stream(client, run_id)[-1]["type"] == "complete"
    detail = client.get(f"/api/invoices/{run_id}").json()
    assert detail["matched_po_number"] == "PO-2026-1001" and len(detail["stages"]) == 6
    assert client.get(f"/api/invoices/{run_id}/pdf").headers["content-type"] == "application/pdf"
    assert client.get("/api/pos/PO-2026-1001").json()["status"] == "CLOSED"


def test_upload_rejects_non_pdf(client):
    r = client.post("/api/invoices/upload", files={"file": ("x.pdf", b"hello", "application/pdf")})
    assert r.status_code == 422


def test_hitl_resolve_learns_policy_and_applies_it(client, invoice_files):
    run_id = _upload(client, invoice_files / "08_freight_variance_cobalt.pdf")
    evs = _stream(client, run_id)
    assert evs[-1]["status"] == "NEEDS_REVIEW", evs

    r = client.post(f"/api/invoices/{run_id}/resolve", json={
        "action": "APPROVE", "reviewer": "dana.ap", "note": "freight agreed by phone",
        "policy_rule": "For Cobalt Cloud, accept freight up to ₹6,000 without review.",
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["run"]["status"] == "APPROVED" and body["run"]["auto_decided"] is False
    assert body["policy_rule"]["structured_override"]["max_freight_abs"] == "6000.00"
    assert "waive_rules" not in body["policy_rule"]["structured_override"]  # a limit, not a blanket waiver
    assert client.get("/api/pos/PO-2026-1005").json()["invoiced_amount_to_date"] == "148800.00"
    assert client.post(f"/api/invoices/{run_id}/resolve", json={"action": "REJECT"}).status_code == 409

    policies = client.get("/api/policies").json()
    assert len(policies) == 1 and policies[0]["vendor_id"] == 3

    # The same freight pattern now auto-approves thanks to learned memory (new invoice number to avoid dup).
    from app.invoice_pdf import render_pdf
    from scripts.generate_test_invoices import CASES

    spec = next(c[3] for c in CASES if c[0].startswith("08_"))
    spec.invoice_number, spec.invoice_date = "CC-2026-3499", "2026-12-20"
    spec.lines = [("SAAS-OBS-SEAT", "Observability platform seat, annual", "25", "2880.00")]  # 72,000 + 4,800 freight
    r = client.post("/api/invoices/upload", files={"file": ("again.pdf", render_pdf(spec), "application/pdf")})
    events = _stream(client, r.json()["run_id"])
    assert events[-1]["status"] == "APPROVED", events[-1]["violations"]

    assert client.delete(f"/api/policies/{policies[0]['id']}").json()["active"] is False
    assert client.get("/api/policies").json() == []


def test_metrics(client, invoice_files):
    for name in ["01_happy_path_apex_PO-1001.pdf", "05_closed_po_northfield.pdf", "02_near_duplicate_blueriver.pdf"]:
        _stream(client, _upload(client, invoice_files / name))
    m = client.get("/api/metrics").json()
    assert m["total_runs"] == 4  # + seeded INV-8841
    assert m["by_status"] == {"APPROVED": 2, "NEEDS_REVIEW": 1, "REJECTED": 1}
    assert m["auto_approval_rate_pct"] == "50.00"
    # rejected Northfield 1,92,000 + near-duplicate held 9,60,000
    assert D(m["amount_protected"]) == D("1152000.00")
    assert D(m["estimated_hours_saved"]) == D("0.75")  # (4*12 - 1*3) / 60
    assert m["avg_latency_ms"] is not None


# ------------------------------------------------------------------ live Gemini client rules (no network)

class _Usage:
    prompt_token_count = 1000
    candidates_token_count = 150
    thoughts_token_count = 50


class _Cand:
    finish_reason = "STOP"


class _Resp:
    usage_metadata = _Usage()
    prompt_feedback = None
    candidates = [_Cand()]
    parsed = None
    text = '{"manager_summary": "ok", "vendor_email": null}'


def _fake_gemini(llm_mod, generate):
    client = llm_mod.GeminiLLM.__new__(llm_mod.GeminiLLM)
    client.settings = llm_mod.get_settings()
    models = type("M", (), {"generate_content": staticmethod(generate)})()
    client.client = type("C", (), {"aio": type("A", (), {"models": models})()})()
    return client


@pytest.mark.anyio
async def test_gemini_retries_429_with_backoff_and_uses_structured_json(monkeypatch):
    from google.genai import errors

    from app.engine import llm as llm_mod
    from app.engine.schemas_llm import Narrative

    calls, sleeps = [], []

    async def generate(**kwargs):
        calls.append(kwargs)
        if len(calls) < 3:
            raise errors.ClientError(429, {"error": {"code": 429, "message": "quota", "status": "RESOURCE_EXHAUSTED"}})
        return _Resp()

    async def fake_sleep(s):
        sleeps.append(s)

    monkeypatch.setattr(llm_mod.asyncio, "sleep", fake_sleep)
    out, usage = await _fake_gemini(llm_mod, generate).write_narrative({"decision": "APPROVED"})
    assert out == {"manager_summary": "ok", "vendor_email": None}
    assert len(calls) == 3 and len(sleeps) == 2 and sleeps[0] < sleeps[1]
    for kw in calls:
        assert kw["model"] == "gemini-3.5-flash-lite"
        cfg = kw["config"]
        assert cfg.response_mime_type == "application/json" and cfg.response_schema is Narrative
        assert cfg.temperature is None and cfg.top_p is None
    # paid-equivalent: 1000 in * 26.40/M + (150 + 50 thinking) out * 220.00/M
    assert usage.input_tokens == 1000 and usage.output_tokens == 200
    assert usage.cost_inr == D("0.070400")


@pytest.mark.anyio
async def test_gemini_does_not_retry_400(monkeypatch):
    from google.genai import errors

    from app.engine import llm as llm_mod

    calls = []

    async def generate(**kwargs):
        calls.append(kwargs)
        raise errors.ClientError(400, {"error": {"code": 400, "message": "bad", "status": "INVALID_ARGUMENT"}})

    with pytest.raises(llm_mod.LLMError):
        await _fake_gemini(llm_mod, generate).parse_policy("x", None)
    assert len(calls) == 1


@pytest.mark.anyio
async def test_extraction_model_env_override_and_pydantic_schema(monkeypatch):
    from app.config import Settings
    from app.engine import llm as llm_mod
    from app.engine.schemas_llm import InvoiceExtraction

    monkeypatch.setenv("GEMINI_EXTRACTION_MODEL", "gemini-3.8-flash")
    settings = Settings()
    assert settings.extraction_model == "gemini-3.8-flash" and settings.triage_model == "gemini-3.5-flash-lite"

    seen = {}
    payload = InvoiceExtraction(
        vendor_name="Apex Industrial Supplies Pvt. Ltd.", invoice_number="INV-1", grand_total="800.00",
        field_confidence={f: 0.9 for f in InvoiceExtraction.model_fields["field_confidence"].annotation.model_fields},
    )

    class R(_Resp):
        parsed = payload

    async def generate(**kwargs):
        seen.update(kwargs)
        return R()

    client = _fake_gemini(llm_mod, generate)
    client.settings = settings
    data, usage = await client.extract_invoice("some text", [b"\x89PNG fake"])
    assert seen["model"] == "gemini-3.8-flash" and seen["config"].response_schema is InvoiceExtraction
    assert data["grand_total"] == "800.00" and isinstance(data["line_items"], list)
    assert len(seen["contents"]) == 3  # image part + text + instruction


def test_samples_list_and_run_through_real_pipeline(client, invoice_files):
    samples = client.get("/api/samples").json()
    names = [s["name"] for s in samples]
    assert len(samples) == 13 and names[0].startswith("01_happy_path") and names[-1].endswith(".eml")
    tags = {s["tag"] for s in samples if s["highlight"]}
    assert {"happy", "scanned", "split", "implicit", "freight", "freight2", "fraud", "math", "tax", "vat",
            "email"} <= tags
    r = client.post(f"/api/samples/{names[0]}/run")
    assert r.status_code == 202 and r.json()["source"] == "sample"
    assert _stream(client, r.json()["run_id"])[-1]["status"] == "APPROVED"
    assert client.post("/api/samples/..%2F..%2Fetc%2Fpasswd/run").status_code == 404
    assert client.post("/api/samples/nope.pdf/run").status_code == 404


def test_auto_rejection_can_be_overridden_once(client, invoice_files):
    run_id = client.post("/api/samples/05_closed_po_northfield.pdf/run").json()["run_id"]
    assert _stream(client, run_id)[-1]["status"] == "REJECTED"
    r = client.post(f"/api/invoices/{run_id}/resolve", json={"action": "REJECT", "reviewer": "jay"})
    assert r.status_code == 200 and r.json()["run"]["auto_decided"] is False
    assert client.post(f"/api/invoices/{run_id}/resolve", json={"action": "APPROVE"}).status_code == 409


def test_run_summary_has_variance(client, invoice_files):
    run_id = client.post("/api/samples/08_freight_variance_cobalt.pdf/run").json()["run_id"]
    _stream(client, run_id)
    row = next(r for r in client.get("/api/invoices").json() if r["id"] == run_id)
    assert row["variance"] == "4800.00"


def test_upload_validation_type_and_size(client, monkeypatch):
    from app.api_invoices import settings as api_settings

    r = client.post("/api/invoices/upload", files={"file": ("notes.txt", b"%PDF-1.4 x", "text/plain")})
    assert r.status_code == 415
    r = client.post("/api/invoices/upload", files={"file": ("evil.pdf", b"MZ\x90\x00 not a pdf", "application/pdf")})
    assert r.status_code == 422
    monkeypatch.setattr(api_settings, "max_upload_mb", 1)
    big = b"%PDF-1.4\n" + b"0" * (1024 * 1024 + 10)
    r = client.post("/api/invoices/upload", files={"file": ("big.pdf", big, "application/pdf")})
    assert r.status_code == 413


def test_cors_allows_localhost_and_configured_vercel_origin():
    from fastapi.testclient import TestClient

    from app.config import Settings

    s = Settings(cors_origins="http://localhost:3000,https://ap-sentinel.vercel.app/",
                 cors_origin_regex=r"https://ap-sentinel(-[a-z0-9-]+)?\.vercel\.app")
    assert s.cors_origin_list == ["http://localhost:3000", "https://ap-sentinel.vercel.app"]

    from fastapi import FastAPI
    from fastapi.middleware.cors import CORSMiddleware

    app = FastAPI()
    app.add_middleware(CORSMiddleware, allow_origins=s.cors_origin_list, allow_origin_regex=s.cors_regex,
                       allow_methods=["*"], allow_headers=["*"])

    @app.get("/x")
    def x():
        return {}

    c = TestClient(app)
    for origin, allowed in [("http://localhost:3000", True), ("https://ap-sentinel.vercel.app", True),
                            ("https://ap-sentinel-git-main-jay.vercel.app", True), ("https://evil.example", False)]:
        r = c.options("/x", headers={"Origin": origin, "Access-Control-Request-Method": "POST"})
        assert (r.headers.get("access-control-allow-origin") == origin) is allowed, origin


def test_ping_and_sse_headers(client):
    assert client.get("/api/ping").json() == {"status": "ok"}
    with client.stream("GET", "/api/invoices/1/stream") as r:
        assert r.headers.get("x-accel-buffering") == "no"


def test_demo_script_order(client, invoice_files):
    """The exact order in docs/DEMO_SCRIPT_5MIN.md (offline engine)."""
    def run(name):
        rid = client.post(f"/api/samples/{name}/run").json()["run_id"]
        return rid, _stream(client, rid)[-1]

    assert run("01_happy_path_apex_PO-1001.pdf")[1]["status"] == "APPROVED"
    assert run("03_split_po_blueriver_second_half.pdf")[1]["status"] == "APPROVED"
    assert client.get("/api/pos/PO-2026-1002").json()["invoiced_amount_to_date"] == "1920000.00"
    assert run("09_scanned_cobalt_vision.pdf")[1]["status"] == "NEEDS_REVIEW"  # offline cannot read scans
    rid, ev = run("08_freight_variance_cobalt.pdf")
    assert ev["status"] == "NEEDS_REVIEW" and ev["drafted_action_email"]
    client.post(f"/api/invoices/{rid}/resolve", json={
        "action": "APPROVE", "policy_rule": "For Cobalt Cloud, accept freight up to ₹6,000 without review."})
    _, ev = run("10_freight_followup_cobalt.pdf")
    assert ev["status"] == "APPROVED" and ev["matched_po_number"] == "PO-2026-1005"
    _, ev = run("02_near_duplicate_blueriver.pdf")
    assert ev["status"] == "REJECTED"
    assert {"NEAR_DUPLICATE", "PO_CLOSED"} <= {v["code"] for v in ev["violations"]}
    assert client.get("/api/metrics").json()["amount_protected"] == "960000.00"


def test_live_mode_capacity_on_po_1005():
    """If Gemini reads the scan and approves it, 08 and 10 must still fit PO-2026-1005's ceiling."""
    from decimal import Decimal as D

    from app.engine.matcher import check_drawdown

    invoiced = D("0.00")
    for amount in (D("72000.00"), D("148800.00"), D("76800.00")):  # 09 scan, 08 freight (HITL), 10 follow-up
        dd = check_drawdown(D("344000.00"), invoiced, amount, D("2.00"), D("8000.00"))
        assert dd["passed"]
        invoiced += amount
