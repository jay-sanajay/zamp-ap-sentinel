"""Live-demo hardening: messy LLM output, missing fields, crashes, restarts, rate-limit notices, error JSON.

Every case must end in a terminal decision with all six stage rows written: never a traceback, never a run
stuck in PROCESSING.
"""

from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.engine import llm as llm_mod
from app.engine.llm import OfflineLLM, set_llm
from app.engine.pipeline import recover_interrupted_runs, run_pipeline
from app.models import InvoiceRun, PurchaseOrder, RunStageEvent, RunStatus

HAPPY = "01_happy_path_apex_PO-1001.pdf"


class PatchedLLM(OfflineLLM):
    """Offline parser, then a patch applied to its output to simulate a messy or partial Gemini read."""

    def __init__(self, patch):
        self.patch = patch

    async def extract_invoice(self, text, images):
        data, usage = await super().extract_invoice(text, images)
        self.patch(data)
        return data, usage


async def _process(db, path):
    from app.engine.ingest import sha256

    data = path.read_bytes()
    run = InvoiceRun(filename=path.name, file_hash=sha256(data))
    db.add(run)
    await db.commit()
    await run_pipeline(run.id, data, path.name)
    run = (await db.execute(select(InvoiceRun).where(InvoiceRun.id == run.id)
                            .execution_options(populate_existing=True))).scalar_one()
    stages = (await db.execute(select(RunStageEvent).where(RunStageEvent.run_id == run.id))).scalars().all()
    return run, stages


def _set(**fields):
    def patch(d):
        d.update(fields)
    return patch


def _codes(run):
    return {v["code"] for v in run.rule_violations if v["severity"] != "INFO"}


def _missing_message(run):
    return " ".join(v["message"] for v in run.rule_violations if v["code"] == "MISSING_FIELDS")


@pytest.mark.anyio
@pytest.mark.parametrize("patch, expect_in_message", [
    (_set(invoice_number=None), ["invoice_number"]),
    (_set(grand_total=None), ["grand_total"]),
    (_set(invoice_date=None), ["invoice_date"]),
    (_set(vendor_name=None), ["vendor_name"]),
    (_set(invoice_number=None, grand_total=None), ["invoice_number", "grand_total"]),
    (_set(invoice_number="", grand_total="", invoice_date=""), ["invoice_number", "grand_total", "invoice_date"]),
    (_set(grand_total="N/A"), ["grand_total (unparseable)"]),
    (_set(invoice_date="31/31/2026"), ["invoice_date (unparseable)"]),
], ids=["no_invoice_number", "no_grand_total", "no_date", "no_vendor_name", "no_number_and_total",
        "empty_strings", "garbage_total", "garbage_date"])
async def test_missing_critical_fields_never_crash(db, invoice_files, patch, expect_in_message):
    set_llm(PatchedLLM(patch))
    run, stages = await _process(db, invoice_files / HAPPY)
    assert run.status in (RunStatus.NEEDS_REVIEW, RunStatus.REJECTED), run.rule_violations
    assert "SYSTEM_ERROR" not in _codes(run), run.rule_violations
    assert "MISSING_FIELDS" in _codes(run)
    for field in expect_in_message:
        assert field in _missing_message(run)
    assert sorted(s.stage_index for s in stages) == [1, 2, 3, 4, 5, 6]
    assert run.decision_summary
    # nothing was paid: the PO balance is untouched
    po = (await db.execute(select(PurchaseOrder).where(PurchaseOrder.po_number == "PO-2026-1001")
                           .execution_options(populate_existing=True))).scalar_one()
    assert po.invoiced_amount_to_date == D("0.00")


@pytest.mark.anyio
@pytest.mark.parametrize("patch", [
    _set(line_items=None),
    _set(line_items=[]),
    _set(line_items=[{"description": None, "qty": "abc", "unit_price": None, "total": "x"}]),
    _set(field_confidence=None),
    _set(po_number=None),
    _set(subtotal=None, tax_amount=None, shipping_freight=None),
    _set(currency=None),
    _set(vendor_tax_id=None, bank_last4=None),
], ids=["lines_null", "lines_empty", "garbage_line", "no_confidence", "no_po", "no_subtotals", "no_currency",
        "no_tax_id"])
async def test_messy_extraction_never_crashes(db, invoice_files, patch):
    set_llm(PatchedLLM(patch))
    run, stages = await _process(db, invoice_files / HAPPY)
    assert run.status != RunStatus.PROCESSING
    assert "SYSTEM_ERROR" not in _codes(run), run.rule_violations
    assert sorted(s.stage_index for s in stages) == [1, 2, 3, 4, 5, 6]


@pytest.mark.anyio
async def test_missing_po_number_falls_back_to_implicit_match(db, invoice_files):
    set_llm(PatchedLLM(_set(po_number=None)))
    run, _ = await _process(db, invoice_files / HAPPY)
    assert run.status == RunStatus.APPROVED and run.matched_po_number == "PO-2026-1001"


async def _po(db, number):
    return (await db.execute(select(PurchaseOrder).where(PurchaseOrder.po_number == number)
                             .execution_options(populate_existing=True))).scalar_one()


@pytest.mark.anyio
async def test_bundled_single_line_with_separate_tax_approves_net_of_tax(db, invoice_files):
    """One bundled line for the whole PO, GST added on top: matches the PO and draws down net of tax."""
    def patch(d):
        d.update(line_items=[{"sku": None, "description": "Safety equipment bundle", "qty": "1",
                              "unit_price": "848000.00", "total": "848000.00"}],
                 subtotal="848000.00", tax_amount="69960.00", shipping_freight="0.00", grand_total="917960.00")
    set_llm(PatchedLLM(patch))
    run, stages = await _process(db, invoice_files / HAPPY)
    assert run.status == RunStatus.APPROVED, run.rule_violations
    assert run.grand_total == D("917960.00")
    po_stage = next(s for s in stages if s.stage_name == "PO_MATCH")
    assert po_stage.detail_json["variance"]["bundled"]["matched_against"] == "full PO"
    assert po_stage.detail_json["drawdown"]["this_invoice"] == "848000.00"  # tax never consumes the PO
    assert (await _po(db, "PO-2026-1001")).invoiced_amount_to_date == D("848000.00")


@pytest.mark.anyio
async def test_bundled_line_that_does_not_match_the_po_goes_to_review(db, invoice_files):
    def patch(d):
        d.update(line_items=[{"sku": None, "description": "Misc services", "qty": "1",
                              "unit_price": "720000.00", "total": "720000.00"}],
                 subtotal="720000.00", tax_amount=None, shipping_freight="0.00", grand_total="720000.00")
    set_llm(PatchedLLM(patch))
    run, _ = await _process(db, invoice_files / HAPPY)
    assert run.status == RunStatus.NEEDS_REVIEW and "UNMATCHED_LINE" in _codes(run)


@pytest.mark.anyio
async def test_vat_inclusive_prices_reconcile_and_compare_net(db, invoice_files):
    """Embedded GST: lines already include tax, total = subtotal; goods compare to the PO net of the VAT."""
    def patch(d):
        # PO-1001 is 8,48,000 net; same goods billed GST-inclusive at 20% -> 10,17,600 with 1,69,600 inside
        d.update(line_items=[{"sku": None, "description": "Safety equipment bundle (GST incl.)", "qty": "1",
                              "unit_price": "1017600.00", "total": "1017600.00"}],
                 subtotal="1017600.00", tax_amount="169600.00", tax_inclusive=True, shipping_freight="0.00",
                 grand_total="1017600.00")
    set_llm(PatchedLLM(patch))
    run, _ = await _process(db, invoice_files / HAPPY)
    assert not {"TOTAL_MISMATCH", "PO_OVERDRAWN", "PRICE_VARIANCE"} & _codes(run), run.rule_violations
    assert run.status == RunStatus.APPROVED
    assert run.math_audit["tax_treatment"] == "embedded" and run.math_audit["po_amount"] == "848000.00"
    assert (await _po(db, "PO-2026-1001")).invoiced_amount_to_date == D("848000.00")


@pytest.mark.anyio
async def test_implausible_tax_rate_is_flagged(db, invoice_files):
    def patch(d):
        d.update(tax_amount="424000.00", grand_total="1272000.00")  # 50% "tax" on 8,48,000 of goods
    set_llm(PatchedLLM(patch))
    run, _ = await _process(db, invoice_files / HAPPY)
    assert "TAX_RATE_UNUSUAL" in _codes(run) and run.status == RunStatus.NEEDS_REVIEW


@pytest.mark.anyio
async def test_embedded_tax_without_separate_line(db, invoice_files):
    """Tax-inclusive pricing (no tax line): totals still reconcile and the clean invoice auto-approves."""
    set_llm(PatchedLLM(_set(tax_amount=None)))
    run, _ = await _process(db, invoice_files / HAPPY)
    assert run.status == RunStatus.APPROVED, run.rule_violations


@pytest.mark.anyio
async def test_crash_outside_a_stage_still_ends_the_run(db, invoice_files, monkeypatch):
    from app.engine import pipeline

    async def boom(*a, **k):
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(pipeline, "_stage_begin", boom)
    run, _ = await _process(db, invoice_files / HAPPY)
    assert run.status == RunStatus.NEEDS_REVIEW
    assert "SYSTEM_ERROR" in _codes(run) and "interrupted" in run.decision_summary


@pytest.mark.anyio
async def test_runs_stuck_in_processing_are_recovered_at_startup(db):
    run = InvoiceRun(filename="x.pdf", file_hash="f" * 64)
    db.add(run)
    await db.commit()
    assert run.status == RunStatus.PROCESSING
    assert await recover_interrupted_runs() >= 1
    await db.refresh(run)
    assert run.status == RunStatus.NEEDS_REVIEW


@pytest.mark.anyio
async def test_gemini_429_backoff_publishes_live_notice(monkeypatch):
    from google.genai import errors

    from tests.test_api_engine import _fake_gemini, _Resp

    calls, notices = [], []

    async def generate(**kwargs):
        calls.append(1)
        if len(calls) < 2:
            raise errors.ClientError(429, {"error": {"code": 429, "message": "quota", "status": "RESOURCE_EXHAUSTED"}})
        return _Resp()

    async def no_sleep(_):
        return None

    async def hook(payload):
        notices.append(payload)

    monkeypatch.setattr(llm_mod.asyncio, "sleep", no_sleep)
    token = llm_mod.notice_hook.set(hook)
    try:
        await _fake_gemini(llm_mod, generate).write_narrative({"decision": "APPROVED"})
    finally:
        llm_mod.notice_hook.reset(token)
    assert len(notices) == 1
    assert notices[0]["kind"] == "llm_retry" and "rate limit (429)" in notices[0]["message"]


def test_unhandled_errors_return_json_detail_with_cors():
    from app.main import app

    async def explode():
        raise ValueError("kaboom")

    app.add_api_route("/api/__test_explode", explode)
    try:
        with TestClient(app, raise_server_exceptions=False) as c:
            r = c.get("/api/__test_explode", headers={"Origin": "http://localhost:3000"})
        assert r.status_code == 500
        assert r.headers["content-type"].startswith("application/json")
        assert "ValueError" in r.json()["detail"] and "Traceback" not in r.text
        assert r.headers.get("access-control-allow-origin") == "http://localhost:3000"
    finally:
        app.router.routes = [rt for rt in app.router.routes if getattr(rt, "path", "") != "/api/__test_explode"]


@pytest.mark.parametrize("payload, code", [
    (b"", 422),                                  # empty file
    (b"%PDF-1.7\n garbage that is not a pdf", 422),  # corrupt PDF body
    (b"hello world", 422),                       # wrong magic bytes, .pdf name
])
def test_bad_pdf_uploads_get_clean_json_errors(client, payload, code):
    r = client.post("/api/invoices/upload", files={"file": ("x.pdf", payload, "application/pdf")})
    assert r.status_code == code, r.text
    assert isinstance(r.json()["detail"], str)


# ------------------------------------------------------------------ PS-1 input variety: new demo samples

def _run_sample(client, name):
    from tests.test_api_engine import _stream

    r = client.post(f"/api/samples/{name}/run")
    assert r.status_code == 202, r.text
    body = r.json()
    return body, _stream(client, body["run_id"])[-1]


def test_sample_11_bundled_line_with_sales_tax_is_approved_net_of_tax(client, invoice_files):
    _, ev = _run_sample(client, "11_bundled_gst_northfield.pdf")
    assert ev["status"] == "APPROVED", ev["violations"]
    po = client.get("/api/pos/PO-2026-1007").json()
    assert po["invoiced_amount_to_date"] == "528000.00" and po["status"] == "CLOSED"  # 95,040 GST not drawn


def test_sample_12_vat_inclusive_is_approved_and_draws_net(client, invoice_files):
    body, ev = _run_sample(client, "12_gst_inclusive_apex.pdf")
    assert ev["status"] == "APPROVED", ev["violations"]
    detail = client.get(f"/api/invoices/{body['run_id']}").json()
    assert detail["math_audit"]["tax_treatment"] == "embedded"
    assert detail["extracted_data"]["tax_inclusive"] is True
    assert client.get("/api/pos/PO-2026-1008").json()["invoiced_amount_to_date"] == "288000.00"


def test_sample_13_email_with_missing_number_and_date(client, invoice_files):
    body, ev = _run_sample(client, "13_email_missing_number_and_date_cobalt.eml")
    assert body["source"] == "email" and body["email"]["from"] == "billing@cobaltcloud.example"
    assert ev["status"] == "NEEDS_REVIEW"
    missing = next(v for v in ev["violations"] if v["code"] == "MISSING_FIELDS")
    assert "invoice_number" in missing["message"] and "invoice_date" in missing["message"]
    assert ev["drafted_action_email"]
    detail = client.get(f"/api/invoices/{body['run_id']}").json()
    assert detail["intake"]["channel"] == "email" and detail["intake"]["subject"].startswith("Invoice for")
    assert detail["filename"] == "Cobalt_invoice_seats.pdf" and detail["has_pdf"] is True


def test_email_upload_with_two_pdfs_starts_two_runs_and_rejects_bad_emails(client, invoice_files):
    from email.message import EmailMessage

    msg = EmailMessage()
    msg["From"] = "Apex AR <ar@apex.example>"
    msg["Subject"] = "Two invoices"
    msg.set_content("attached")
    for n in ("01_happy_path_apex_PO-1001.pdf", "07_math_error_cobalt.pdf"):
        msg.add_attachment((invoice_files / n).read_bytes(), maintype="application", subtype="pdf", filename=n)
    msg.add_attachment(b"not an invoice", maintype="text", subtype="plain", filename="notes.txt")
    r = client.post("/api/invoices/upload", files={"file": ("fwd.eml", msg.as_bytes(), "message/rfc822")})
    assert r.status_code == 202, r.text
    assert len(r.json()["run_ids"]) == 2
    detail = client.get(f"/api/invoices/{r.json()['run_ids'][1]}").json()
    assert detail["intake"]["attachments_total"] == 2 and detail["intake"]["skipped"] == ["notes.txt"]

    no_pdf = EmailMessage()
    no_pdf["From"] = "x@y.example"
    no_pdf.set_content("forgot the attachment")
    r = client.post("/api/invoices/upload", files={"file": ("x.eml", no_pdf.as_bytes(), "message/rfc822")})
    assert r.status_code == 422 and "no PDF invoice attached" in r.json()["detail"]
    r = client.post("/api/invoices/upload", files={"file": ("x.eml", b"", "message/rfc822")})
    assert r.status_code == 422


def test_full_demo_order_with_new_samples_keeps_every_expectation(client, invoice_files):
    """The complete presentation order, including the three new PS-1 input variants, stays stable."""
    from tests.test_api_engine import _stream

    expected = [
        ("01_happy_path_apex_PO-1001.pdf", "APPROVED"),
        ("03_split_po_blueriver_second_half.pdf", "APPROVED"),
        ("09_scanned_cobalt_vision.pdf", "NEEDS_REVIEW"),  # offline engine cannot read scans
        ("08_freight_variance_cobalt.pdf", "NEEDS_REVIEW"),
    ]
    for name, status in expected:
        assert _run_sample(client, name)[1]["status"] == status, name
    rid = client.get("/api/invoices").json()[0]["id"]
    client.post(f"/api/invoices/{rid}/resolve", json={
        "action": "APPROVE", "policy_rule": "For Cobalt Cloud, accept freight up to ₹6,000 without review."})
    for name, status in [("10_freight_followup_cobalt.pdf", "APPROVED"),
                         ("11_bundled_gst_northfield.pdf", "APPROVED"),
                         ("12_gst_inclusive_apex.pdf", "APPROVED"),
                         ("13_email_missing_number_and_date_cobalt.eml", "NEEDS_REVIEW"),
                         ("02_near_duplicate_blueriver.pdf", "REJECTED")]:
        assert _run_sample(client, name)[1]["status"] == status, name
    _ = _stream
