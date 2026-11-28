"""Reconciliation table, save-rule + re-run, live vendor / PO creation, ERP export, review race safety."""

import asyncio
import csv
import io
from decimal import Decimal as D

import httpx
import pytest

from app.engine.llm import OfflineLLM, set_llm
from tests.test_api_engine import _stream, _upload

RULE = "For Cobalt Cloud, accept freight up to ₹6,000 without review."


def _sample(client, name):
    r = client.post(f"/api/samples/{name}/run")
    assert r.status_code == 202, r.text
    run_id = r.json()["run_id"]
    ev = _stream(client, run_id)[-1]
    return run_id, ev, client.get(f"/api/invoices/{run_id}").json()


VENDOR = {"legal_name": "Sahyadri Components Pvt. Ltd.", "tax_id": "27AAKCS1234F1Z5", "bank_last4": "5512",
          "aliases": ["Sahyadri Components"]}


def _po_body(vendor_id, number="PO-2026-2001"):
    return {"po_number": number, "vendor_id": vendor_id, "line_items": [
        {"sku": "BRG-6204", "description": "Deep groove ball bearing", "qty": "250", "unit_price": "182.50"},
        {"description": "Gearbox seal kit", "qty": "12", "unit_price": "1435.00"}]}


# ------------------------------------------------------------------ line-item reconciliation

def test_reconciliation_shows_exact_freight_variance(client, invoice_files):
    _, _, detail = _sample(client, "08_freight_variance_cobalt.pdf")
    rec = detail["reconciliation"]
    assert rec["po_number"] == "PO-2026-1005" and rec["remaining_before"] == "344000.00"
    line = rec["lines"][0]
    assert line["status"] == "MATCH" and line["variance"] == "0.00" and line["po_qty"] == "50"
    assert [li["sku"] for li in rec["not_billed"]] == ["SAAS-ONB"]
    freight = next(f for f in rec["flags"] if f["kind"] == "FREIGHT")
    assert freight["amount"] == "4800.00" and freight["severity"] == "REVIEW"
    assert freight["label"] == "+₹4,800.00 freight variance" and rec["within_tolerance"] is False


@pytest.mark.parametrize("name, statuses", [
    ("01_happy_path_apex_PO-1001.pdf", {"MATCH"}),
    ("04_implicit_po_cobalt.pdf", {"MATCH"}),
    ("11_bundled_gst_northfield.pdf", {"BUNDLED"}),
    ("12_gst_inclusive_apex.pdf", {"MATCH"}),  # GST inside the price is not a price variance
])
def test_reconciliation_line_statuses(client, invoice_files, name, statuses):
    _, _, detail = _sample(client, name)
    rec = detail["reconciliation"]
    assert {li["status"] for li in rec["lines"]} == statuses
    assert not [f for f in rec["flags"] if f["severity"] in ("REVIEW", "BLOCK")], rec["flags"]


def test_reconciliation_flags_quantity_and_price_overbilling(client, invoice_files):
    from app.invoice_pdf import render_pdf
    from scripts.generate_test_invoices import APEX, spec

    pdf = render_pdf(spec(APEX, invoice_number="INV-OVER-1", invoice_date="2026-11-20", due_date="2026-12-20",
                          po_number="PO-2026-1001", bank_last4="4417", lines=[
                              ("SAF-HLM-01", "ANSI Type II safety helmet", "210", "1480.00"),
                              ("SAF-VST-02", "Class 2 hi-vis vest", "200", "1000.00")]))
    r = client.post("/api/invoices/upload", files={"file": ("over.pdf", pdf, "application/pdf")})
    assert _stream(client, r.json()["run_id"])[-1]["status"] == "NEEDS_REVIEW"
    detail = client.get(f"/api/invoices/{r.json()['run_id']}").json()
    assert "QTY_OVERBILLED" in {v["code"] for v in detail["rule_violations"]}
    rec = detail["reconciliation"]
    first, second = rec["lines"]
    assert first["status"] == "QTY_OVER" and first["variance"] == "14800.00"
    assert second["status"] == "PRICE_OVER" and second["variance"] == "4000.00"


def test_unmatched_vendor_has_no_reconciliation(client):
    assert client.get("/api/invoices/1").json()["reconciliation"] is None  # seeded historical run


# ------------------------------------------------------------------ teach a rule, then re-run the same PDF

def test_save_rule_then_rerun_flips_review_to_approved(client, invoice_files):
    old_id, ev, _ = _sample(client, "08_freight_variance_cobalt.pdf")
    assert ev["status"] == "NEEDS_REVIEW"
    r = client.post(f"/api/invoices/{old_id}/policy", json={"policy_rule": RULE, "reviewer": "asha"})
    assert r.status_code == 201, r.text
    assert r.json()["policy_rule"]["structured_override"]["max_freight_abs"] == "6000.00"
    assert client.get(f"/api/invoices/{old_id}").json()["status"] == "NEEDS_REVIEW"  # saving decides nothing

    r = client.post(f"/api/invoices/{old_id}/rerun")
    assert r.status_code == 202, r.text
    new_id = r.json()["run_id"]
    done = _stream(client, new_id)[-1]
    assert done["status"] == "APPROVED", done["violations"]  # not rejected as a duplicate of itself
    assert client.get("/api/pos/PO-2026-1005").json()["invoiced_amount_to_date"] == "148800.00"
    assert client.get(f"/api/invoices/{old_id}").json()["superseded_by"] == new_id
    assert client.get(f"/api/invoices/{new_id}").json()["intake"]["rerun_of"] == old_id

    # the replaced run can no longer be re-run or approved, so the PO cannot be drawn twice
    assert client.post(f"/api/invoices/{old_id}/rerun").status_code == 409
    assert client.post(f"/api/invoices/{old_id}/resolve", json={"action": "APPROVE"}).status_code == 409
    assert client.post(f"/api/invoices/{new_id}/rerun").status_code == 409  # already approved
    metrics = client.get("/api/metrics").json()
    assert metrics["total_runs"] == 2 and metrics["amount_protected"] == "0.00"
    # uploading the same file again is still caught as a duplicate
    assert _sample(client, "08_freight_variance_cobalt.pdf")[1]["status"] == "REJECTED"


def test_rerun_without_a_rule_stays_in_review(client, invoice_files):
    old_id, _, _ = _sample(client, "07_math_error_cobalt.pdf")
    new_id = client.post(f"/api/invoices/{old_id}/rerun").json()["run_id"]
    assert _stream(client, new_id)[-1]["status"] == "NEEDS_REVIEW"


def test_rerun_and_rule_guards(client, invoice_files):
    assert client.post("/api/invoices/1/rerun").status_code == 409  # approved
    assert client.post("/api/invoices/999/rerun").status_code == 404
    run_id, _, _ = _sample(client, "08_freight_variance_cobalt.pdf")
    r = client.post(f"/api/invoices/{run_id}/policy", json={"policy_rule": "be nice to them"})
    assert r.status_code == 422 and "No limit" in r.json()["detail"]
    assert client.get("/api/policies").json() == []


@pytest.mark.parametrize("note", ["Allow up to ₹6,000 freight variance for this vendor",
                                  "accept freight up to ₹6,000"])
def test_rule_wording_variants(client, invoice_files, note):
    run_id, _, _ = _sample(client, "08_freight_variance_cobalt.pdf")
    r = client.post(f"/api/invoices/{run_id}/policy", json={"policy_rule": note})
    assert r.json()["policy_rule"]["structured_override"]["max_freight_abs"] == "6000.00", r.text


@pytest.mark.anyio
async def test_double_approve_draws_the_po_down_only_once(db, invoice_files):
    from app.main import app

    class SlowPolicy(OfflineLLM):
        async def parse_policy(self, rule_text, vendor_name):
            await asyncio.sleep(0.2)  # both requests are inside resolve at the same time
            return await super().parse_policy(rule_text, vendor_name)

    set_llm(SlowPolicy())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        run_id = (await c.post("/api/samples/08_freight_variance_cobalt.pdf/run")).json()["run_id"]
        for _ in range(200):
            if (await c.get(f"/api/invoices/{run_id}")).json()["status"] != "PROCESSING":
                break
            await asyncio.sleep(0.05)
        body = {"action": "APPROVE", "policy_rule": RULE}
        results = await asyncio.gather(*(c.post(f"/api/invoices/{run_id}/resolve", json=body) for _ in range(2)))
        assert sorted(r.status_code for r in results) == [200, 409], [r.text for r in results]
        assert (await c.get("/api/pos/PO-2026-1005")).json()["invoiced_amount_to_date"] == "148800.00"
        assert len((await c.get("/api/policies")).json()) == 1


# ------------------------------------------------------------------ live vendors and purchase orders

def test_create_vendor_and_po_then_invoice_it(client):
    r = client.post("/api/vendors", json=VENDOR)
    assert r.status_code == 201, r.text
    vendor = r.json()
    assert vendor["status"] == "APPROVED" and vendor["default_tolerance_abs"] == "8000.00"

    r = client.post("/api/purchase-orders", json=_po_body(vendor["id"]))
    assert r.status_code == 201, r.text
    po = r.json()
    assert po["total_amount"] == "62845.00" and po["remaining_amount"] == "62845.00" and po["status"] == "OPEN"
    assert po["line_items"][1]["sku"] == "ITEM-02" and po["vendor"]["legal_name"] == VENDOR["legal_name"]

    pdf = client.get("/api/purchase-orders/PO-2026-2001/sample-invoice")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF-")
    run_id = client.post("/api/invoices/upload",
                         files={"file": ("new.pdf", pdf.content, "application/pdf")}).json()["run_id"]
    done = _stream(client, run_id)[-1]
    assert done["status"] == "APPROVED", done["violations"]
    assert client.get("/api/pos/PO-2026-2001").json()["status"] == "CLOSED"

    client.post("/api/reset-demo")  # reset removes custom records
    assert len(client.get("/api/vendors").json()) == 5 and client.get("/api/pos/PO-2026-2001").status_code == 404


@pytest.mark.parametrize("change, status, message", [
    ({"legal_name": "Apex Industrial Supplies Pvt. Ltd."}, 409, "already belongs"),
    ({"aliases": ["Cobalt Cloud"]}, 409, "already belongs"),
    ({"tax_id": "27AABCA3920K1Z7"}, 409, "already belongs"),
    ({"bank_last4": "12"}, 422, "bank last4: must be exactly 4 digits"),
    ({"legal_name": "  "}, 422, "legal name"),
    ({"tax_id": "<script>"}, 422, "tax id"),
    ({"default_tolerance_abs": "-1"}, 422, "default tolerance abs"),
])
def test_vendor_validation(client, change, status, message):
    r = client.post("/api/vendors", json={**VENDOR, **change})
    assert r.status_code == status, r.text
    assert isinstance(r.json()["detail"], str) and message in r.json()["detail"]


@pytest.mark.parametrize("change, status", [
    ({"po_number": "PO-2026-1001"}, 409),
    ({"po_number": "po 2026 1001".replace(" ", "-")}, 409),
    ({"vendor_id": 999}, 404),
    ({"line_items": []}, 422),
    ({"line_items": [{"description": "x", "qty": "0", "unit_price": "1"}]}, 422),
    ({"line_items": [{"description": "x", "qty": "1", "unit_price": "1.005"}]}, 422),
    ({"line_items": [{"description": "x", "qty": "1000000", "unit_price": "999999999.00"}]}, 422),
    ({"line_items": [{"sku": "A", "description": "x", "qty": "1", "unit_price": "1"}] * 2}, 422),
    ({"issue_date": "2026-12-01", "expiry_date": "2026-11-01"}, 422),
])
def test_purchase_order_validation(client, change, status):
    r = client.post("/api/purchase-orders", json={**_po_body(1), **change})
    assert r.status_code == status, r.text
    assert isinstance(r.json()["detail"], str)


# ------------------------------------------------------------------ ERP export

def _erp(client):
    r = client.get("/api/exports/erp.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment; filename=\"ap_sentinel_erp_batch_" in r.headers["content-disposition"]
    return list(csv.DictReader(io.StringIO(r.text)))


def test_erp_export_lists_only_approved_invoices(client, invoice_files):
    _sample(client, "01_happy_path_apex_PO-1001.pdf")
    _sample(client, "05_closed_po_northfield.pdf")
    review_id, _, _ = _sample(client, "08_freight_variance_cobalt.pdf")
    rows = _erp(client)
    assert list(rows[0]) == ["vendor_id", "vendor_name", "invoice_number", "po_number", "currency",
                             "approved_amount", "approved_at", "run_id"]
    assert [r["invoice_number"] for r in rows] == ["INV-8841", "INV-AX-55120"]
    assert rows[1]["approved_amount"] == "848000.00" and D(rows[1]["approved_amount"]) == D("848000")
    assert rows[1]["vendor_name"] == "Apex Industrial Supplies Pvt. Ltd." and rows[1]["currency"] == "INR"
    assert rows[1]["approved_at"].endswith("Z")
    client.post(f"/api/invoices/{review_id}/resolve", json={"action": "APPROVE"})
    assert [r["run_id"] for r in _erp(client)][-1] == str(review_id)


def test_erp_export_neutralises_spreadsheet_formulas():
    from app.api_invoices import _csv_text

    assert _csv_text('=HYPERLINK("x")') == '\'=HYPERLINK("x")'
    assert _csv_text("@cmd") == "'@cmd" and _csv_text("INV-1") == "INV-1" and _csv_text(None) == ""
