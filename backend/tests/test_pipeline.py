"""End-to-end: all 9 demo invoices through the real 6-stage pipeline (offline LLM stand-in)."""

import json
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from app.engine.pipeline import run_pipeline
from app.models import InvoiceRun, POStatus, PurchaseOrder, RunStageEvent

EXPECTED_OFFLINE = [
    ("01_happy_path_apex_PO-1001.pdf", "APPROVED", set()),
    ("02_near_duplicate_blueriver.pdf", "NEEDS_REVIEW", {"NEAR_DUPLICATE"}),
    ("03_split_po_blueriver_second_half.pdf", "APPROVED", set()),
    ("04_implicit_po_cobalt.pdf", "APPROVED", set()),
    ("05_closed_po_northfield.pdf", "REJECTED", {"PO_CLOSED", "PO_EXPIRED"}),
    ("06_suspended_vendor_meridian.pdf", "REJECTED", {"VENDOR_SUSPENDED", "BANK_MISMATCH"}),
    ("07_math_error_cobalt.pdf", "NEEDS_REVIEW", {"TOTAL_MISMATCH"}),
    ("08_freight_variance_cobalt.pdf", "NEEDS_REVIEW", {"FREIGHT_VARIANCE"}),
    ("09_scanned_cobalt_vision.pdf", "NEEDS_REVIEW", {"MISSING_FIELDS"}),
]


async def _process(db, path):
    data = path.read_bytes()
    from app.engine.ingest import sha256

    run = InvoiceRun(filename=path.name, file_hash=sha256(data))
    db.add(run)
    await db.commit()
    await run_pipeline(run.id, data, path.name)
    return (await db.execute(select(InvoiceRun).where(InvoiceRun.id == run.id)
                             .execution_options(populate_existing=True))).scalar_one()


@pytest.mark.anyio
async def test_demo_suite(db, invoice_files):
    for name, expected, must_have in EXPECTED_OFFLINE:
        run = await _process(db, invoice_files / name)
        codes = {v["code"] for v in run.rule_violations if v["severity"] != "INFO"}
        assert run.status.value == expected, (name, run.status, run.rule_violations)
        assert must_have <= codes, (name, codes)
        stages = (await db.execute(select(RunStageEvent).where(RunStageEvent.run_id == run.id)
                                   .order_by(RunStageEvent.stage_index))).scalars().all()
        assert [s.stage_index for s in stages] == [1, 2, 3, 4, 5, 6]
        assert all(s.status.value != "RUNNING" for s in stages)
        assert run.total_cost_inr == D("0")  # offline engine is free
        if expected != "APPROVED":
            assert run.drafted_action_email or expected == "NEEDS_REVIEW" and "MISSING_FIELDS" in must_have

    pos = {p.po_number: p for p in (await db.execute(
        select(PurchaseOrder).execution_options(populate_existing=True))).scalars()}
    assert pos["PO-2026-1001"].status == POStatus.CLOSED  # happy path drew it down fully
    assert pos["PO-2026-1002"].invoiced_amount_to_date == D("1920000.00")  # split PO completed
    assert pos["PO-2026-1003"].invoiced_amount_to_date == D("840000.00")  # implicit match drew down 1003
    assert pos["PO-2026-1005"].invoiced_amount_to_date == D("0.00")  # decoy untouched, reviews don't draw
    assert pos["PO-2026-1006"].invoiced_amount_to_date == D("0.00")  # suspended vendor never paid


@pytest.mark.anyio
async def test_exact_resubmission_is_rejected(db, invoice_files):
    first = await _process(db, invoice_files / "01_happy_path_apex_PO-1001.pdf")
    second = await _process(db, invoice_files / "01_happy_path_apex_PO-1001.pdf")
    assert first.status.value == "APPROVED"
    assert second.status.value == "REJECTED"
    assert {"DUPLICATE_INVOICE"} <= {v["code"] for v in second.rule_violations}


@pytest.mark.anyio
async def test_implicit_match_picks_right_po_not_decoy(db, invoice_files):
    run = await _process(db, invoice_files / "04_implicit_po_cobalt.pdf")
    assert run.matched_po_number == "PO-2026-1003"
    po_stage = next(s for s in (await db.execute(select(RunStageEvent).where(
        RunStageEvent.run_id == run.id))).scalars() if s.stage_name == "PO_MATCH")
    assert set(po_stage.detail_json["implicit_candidates"]) == {"PO-2026-1003", "PO-2026-1005"}
    assert json.dumps(run.math_audit)  # serialisable, no floats/Decimals leaking


@pytest.mark.anyio
async def test_garbage_upload_fails_gracefully(db):
    run = InvoiceRun(filename="bad.pdf", file_hash="x")
    db.add(run)
    await db.commit()
    await run_pipeline(run.id, b"%PDF-1.4 not really a pdf", "bad.pdf")
    run = (await db.execute(select(InvoiceRun).where(InvoiceRun.id == run.id)
                            .execution_options(populate_existing=True))).scalar_one()
    assert run.status.value == "REJECTED"
    assert run.rule_violations[0]["code"] == "INVALID_FILE"
