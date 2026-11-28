"""Deterministic math: line math, subtotal, grand total, tolerance, cost accounting."""

from decimal import Decimal as D

from app.engine.costs import CostMeter, Usage, call_cost
from app.engine.matcher import allowed_tolerance, check_variance
from app.engine.validator import audit_math, parse_money


def L(qty, unit, total, sku=None, desc="x"):
    return {"sku": sku, "description": desc, "qty": D(qty), "unit_price": D(unit), "total": D(total)}


def test_clean_invoice_passes():
    a = audit_math([L("200", "18.50", "3700.00"), L("50", "89.00", "4450.00")], D("8150.00"), D("0.00"), D("0.00"), D("8150.00"))
    assert a["passed"] and a["total_delta"] == "0.00" and a["subtotal_delta"] == "0.00"


def test_line_math_error_detected_to_the_cent():
    a = audit_math([L("3", "33.33", "100.00")], D("100.00"), None, None, D("100.00"))
    codes = [i["code"] for i in a["issues"]]
    assert codes == ["LINE_MATH"]
    assert a["issues"][0]["expected"] == "99.99" and a["issues"][0]["delta"] == "0.01"


def test_subtotal_mismatch():
    a = audit_math([L("1", "10.00", "10.00"), L("1", "5.00", "5.00")], D("15.50"), D("0"), D("0"), D("15.50"))
    sub = next(i for i in a["issues"] if i["code"] == "SUBTOTAL_MISMATCH")
    assert sub["delta"] == "0.50" and sub["expected"] == "15.00"


def test_total_includes_tax_and_freight():
    a = audit_math([L("1", "1000.00", "1000.00")], D("1000.00"), D("82.50"), D("17.50"), D("1100.00"))
    assert a["passed"] and a["computed_total"] == "1100.00"
    bad = audit_math([L("1", "1000.00", "1000.00")], D("1000.00"), D("82.50"), D("17.50"), D("1100.01"))
    t = next(i for i in bad["issues"] if i["code"] == "TOTAL_MISMATCH")
    assert t["delta"] == "0.01"


def test_missing_subtotal_falls_back_to_line_sum():
    a = audit_math([L("2", "2.50", "5.00")], None, None, None, D("5.00"))
    assert a["passed"] and a["computed_total"] == "5.00" and a["stated_subtotal"] is None


def test_float_classic_does_not_leak():
    # 0.1 + 0.2 style drift must not exist: 3 lines of 0.10 sum to exactly 0.30
    a = audit_math([L("1", "0.10", "0.10")] * 3, D("0.30"), None, None, D("0.30"))
    assert a["passed"]


def test_parse_money_formats():
    assert parse_money("$1,234.50") == D("1234.50")
    assert parse_money("(100.00)") == D("-100.00")
    assert parse_money("USD 10,600") == D("10600.00")
    assert parse_money(None) is None and parse_money("n/a") is None


def test_tolerance_is_min_of_pct_and_abs():
    assert allowed_tolerance(D("10600.00"), D("2.00"), D("100.00")) == D("100.00")
    assert allowed_tolerance(D("1800.00"), D("2.00"), D("100.00")) == D("36.00")


def test_freight_variance_and_learned_allowance():
    po_lines = [{"sku": "SAAS-OBS-SEAT", "description": "seat", "qty": "50", "unit_price": "36.00", "total": "1800.00"}]
    lines = [L("50", "36.00", "1800.00", sku="SAAS-OBS-SEAT")]
    v = check_variance(lines, po_lines, D("60.00"), D("2.00"), D("100.00"), D("0.00"))
    assert not v["within_tolerance"] and v["tolerance"] == "36.00" and v["total_variance"] == "60.00"
    v2 = check_variance(lines, po_lines, D("60.00"), D("2.00"), D("100.00"), D("75.00"))
    assert v2["within_tolerance"] and v2["freight_excess"] == "0.00"
    # the learned limit is a ceiling, not a waiver: freight far above it still needs review
    v3 = check_variance(lines, po_lines, D("120.00"), D("2.00"), D("100.00"), D("75.00"))
    assert not v3["within_tolerance"] and v3["freight_excess"] == "45.00"


def test_price_variance_and_unmatched_line():
    po_lines = [{"sku": "A", "description": "widget", "qty": "10", "unit_price": "10.00", "total": "100.00"}]
    v = check_variance([L("10", "10.50", "105.00", sku="A"), L("1", "9.00", "9.00", sku="Z", desc="mystery fee")],
                       po_lines, None, D("2.00"), D("100.00"), D("0"))
    assert v["goods_variance"] == "5.00" and v["tolerance"] == "2.00" and not v["within_tolerance"]
    assert len(v["unmatched_lines"]) == 1


def test_paid_equivalent_cost_is_exact():
    # Free Tier: actual spend $0; estimate at $0.30/MTok in, $2.50/MTok out
    assert call_cost("gemini-3.5-flash-lite", 1_000_000, 0) == D("0.300000")
    assert call_cost("gemini-3.8-flash", 0, 1_000_000) == D("2.500000")
    assert call_cost("gemini-3.5-flash-lite", 1_000, 500) == D("0.001550")  # 0.0003 + 0.00125
    assert call_cost("offline", 10_000, 10_000) == D("0")
    m = CostMeter()
    m.add(Usage("gemini-3.5-flash-lite", 12_345, 678))
    m.add(Usage("gemini-3.5-flash-lite", 3_000, 400))
    # (15_345 * 0.30 + 1_078 * 2.50) / 1M = 0.0046035 + 0.002695 = 0.0072985 -> rounded once, half-up
    assert m.total_usd == D("0.007299")
