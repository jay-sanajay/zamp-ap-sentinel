"""Split-PO drawdown and 2-tier duplicate detection."""

from datetime import date
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from app.engine.dedup import InvoiceFingerprint, find_duplicates, line_overlap, match_vendor, normalize_invoice_number
from app.engine.drawdown import DrawdownConflict, apply_po_drawdown
from app.engine.matcher import check_drawdown
from app.models import POStatus, PurchaseOrder, Vendor

# --------------------------------------------------------------- split-PO


def test_second_half_of_split_po_fits_exactly():
    dd = check_drawdown(D("24000.00"), D("12000.00"), D("12000.00"), D("1.00"), D("50.00"))
    assert dd["passed"] and dd["remaining_after"] == "0.00" and dd["ceiling"] == "24050.00"


def test_overbilling_by_one_cent_past_ceiling_fails():
    dd = check_drawdown(D("24000.00"), D("12000.00"), D("12050.01"), D("1.00"), D("50.00"))
    assert not dd["passed"] and dd["over_ceiling_by"] == "0.01"
    at = check_drawdown(D("24000.00"), D("12000.00"), D("12050.00"), D("1.00"), D("50.00"))
    assert at["passed"]


def test_third_invoice_after_po_consumed_fails():
    dd = check_drawdown(D("24000.00"), D("24000.00"), D("12000.00"), D("1.00"), D("50.00"))
    assert not dd["passed"] and dd["over_ceiling_by"] == "11950.00"


@pytest.mark.anyio
async def test_atomic_drawdown_updates_balance_and_status(db):
    res = await apply_po_drawdown(db, "PO-2026-1002", D("960000.00"), pct=D("1.00"), abs_cap=D("4000.00"))
    await db.commit()
    assert res["new_status"] == "CLOSED" and res["new_invoiced_to_date"] == "1920000.00"
    po = (await db.execute(select(PurchaseOrder).where(PurchaseOrder.po_number == "PO-2026-1002")
                           .execution_options(populate_existing=True))).scalar_one()
    assert po.invoiced_amount_to_date == D("1920000.00") and po.status == POStatus.CLOSED
    with pytest.raises(DrawdownConflict):
        await apply_po_drawdown(db, "PO-2026-1002", D("8000.00"), pct=D("1.00"), abs_cap=D("4000.00"))


@pytest.mark.anyio
async def test_partial_drawdown_marks_partially_invoiced(db):
    res = await apply_po_drawdown(db, "PO-2026-1001", D("356000.00"), pct=D("2.00"), abs_cap=D("8000.00"))
    await db.commit()
    assert res["new_status"] == "PARTIALLY_INVOICED" and res["remaining_after"] == "492000.00"


# --------------------------------------------------------------- duplicates

LINES = [
    {"sku": "FRT-LTL-Q4", "description": "LTL freight", "qty": D("1.5"), "total": D("9000.00")},
    {"sku": "FRT-WHS-Q4", "description": "Cross-dock warehousing", "qty": D("1.5"), "total": D("3000.00")},
]


def fp(run_id, **kw):
    base = dict(run_id=run_id, file_hash=f"h{run_id}", vendor_id=2, invoice_number="INV-8841",
                grand_total=D("12000.00"), invoice_date=date(2026, 11, 3), lines=LINES)
    base.update(kw)
    return InvoiceFingerprint(**base)


PRIOR = fp(1)


def test_tier1_identical_file():
    r = find_duplicates(fp(2, file_hash="h1", invoice_number="X"), [PRIOR])
    assert r["tier1"][0]["reason"].startswith("identical file")


def test_tier1_same_number_after_normalisation():
    assert normalize_invoice_number("inv 8841") == normalize_invoice_number("INV-8841")
    r = find_duplicates(fp(2, invoice_number="inv 8841"), [PRIOR])
    assert r["tier1"] and not r["tier2"]


def test_tier2_near_duplicate_different_number():
    r = find_duplicates(fp(2, invoice_number="INV-8814", invoice_date=date(2026, 11, 10)), [PRIOR])
    assert not r["tier1"]
    assert r["tier2"][0]["days_apart"] == 7 and r["tier2"][0]["line_overlap"] == 1.0


def test_tier2_respects_14_day_window():
    assert find_duplicates(fp(2, invoice_number="B", invoice_date=date(2026, 11, 17)), [PRIOR])["tier2"]
    assert not find_duplicates(fp(2, invoice_number="B", invoice_date=date(2026, 11, 18)), [PRIOR])["tier2"]


def test_tier2_requires_identical_total():
    assert not find_duplicates(fp(2, invoice_number="B", grand_total=D("12000.01")), [PRIOR])["tier2"]


def test_tier2_requires_high_line_overlap():
    half = [LINES[0], {"sku": "OTHER", "description": "Other", "qty": D("1"), "total": D("3000.00")}]
    assert line_overlap(half, LINES) == 0.5
    assert not find_duplicates(fp(2, invoice_number="B", lines=half), [PRIOR])["tier2"]


def test_other_vendor_never_matches():
    assert find_duplicates(fp(2, vendor_id=3, invoice_number="INV-8841"), [PRIOR]) == {"tier1": [], "tier2": []}


def test_line_overlap_by_description_when_no_sku():
    a = [{"sku": None, "description": "LTL freight Mumbai Delhi", "total": D("10.00")}]
    b = [{"sku": None, "description": "LTL Freight - Mumbai/Delhi", "total": D("10.00")}]
    assert line_overlap(a, b) == 1.0


@pytest.mark.anyio
async def test_vendor_resolution(db):
    vendors = list((await db.execute(select(Vendor))).scalars())
    assert match_vendor("Blue River Logistics", None, vendors).vendor.legal_name == "BlueRiver Logistics Pvt. Ltd."
    assert match_vendor("APEX INDUSTRIAL SUPPLIES, INC", None, vendors).method in ("EXACT", "ALIAS")
    fuzzy = match_vendor("Cobalt Cloud Servces Inc", None, vendors)
    assert fuzzy.vendor.legal_name == "Cobalt Cloud Services Pvt. Ltd." and fuzzy.method == "FUZZY"
    assert match_vendor("Totally Unknown Widgets", None, vendors).vendor is None
    assert match_vendor("garbled", "27AAFCM4408R1Z2", vendors).method == "TAX_ID"
