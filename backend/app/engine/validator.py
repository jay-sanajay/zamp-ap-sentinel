"""Stage 3: Deterministic math & completeness. Pure Decimal; no LLM involvement."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from ..models import StageStatus
from ..money import fmt_money, to_money
from .context import RunContext, Severity, StageResult

STAGE = "MATH_AUDIT"
ZERO = Decimal("0.00")
MAX_TAX_RATE_PCT = Decimal("40.00")  # the highest Indian GST slab
MANDATORY = ("vendor_name", "invoice_number", "invoice_date", "grand_total")


def parse_money(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, Decimal)):
        return to_money(value)
    # "Rs. 6,000/-" is ordinary Indian notation: drop the marker (and its dot) and the trailing "/-".
    s = re.sub(r"(?i)\brs\.?|\binr\b|/-", "", str(value))
    s = re.sub(r"[^\d.\-()]", "", s)
    if s.startswith("(") and s.endswith(")"):  # accounting negative
        s = "-" + s[1:-1]
    try:
        return to_money(s) if s not in ("", "-", ".") else None
    except (ValueError, InvalidOperation):
        return None


def parse_qty(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(re.sub(r"[^\d.\-]", "", str(value)))
    except InvalidOperation:
        return None


def parse_date(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def audit_math(
    lines: list[dict[str, Any]],
    subtotal: Decimal | None,
    tax: Decimal | None,
    freight: Decimal | None,
    grand_total: Decimal | None,
    tax_inclusive: bool = False,
    currency: str | None = None,
) -> dict[str, Any]:
    """Recompute every total. Returns an audit dict with exact string deltas and an issues list."""
    issues: list[dict[str, str]] = []
    f = lambda d: fmt_money(d, currency)  # noqa: E731
    line_checks = []
    line_sum = ZERO
    for i, li in enumerate(lines, start=1):
        qty, unit, total = li.get("qty"), li.get("unit_price"), li.get("total")
        if total is not None:
            line_sum += total
        if qty is not None and unit is not None and total is not None:
            expected = to_money(qty * unit)
            delta = total - expected
            line_checks.append({"line": i, "expected": str(expected), "stated": str(total), "delta": str(delta)})
            if delta != ZERO:
                issues.append({
                    "code": "LINE_MATH", "message": f"Line {i}: {qty} x {f(unit)} = {f(expected)}, invoice states {f(total)}",
                    "expected": str(expected), "actual": str(total), "delta": str(delta),
                })
        elif total is None:
            issues.append({"code": "LINE_MATH", "message": f"Line {i}: amount missing",
                           "expected": None, "actual": None, "delta": None})

    tax_v = tax if tax is not None else ZERO
    freight_v = freight if freight is not None else ZERO
    effective_subtotal = subtotal if subtotal is not None else (line_sum if lines else None)

    subtotal_delta = None
    if subtotal is not None and lines:
        subtotal_delta = subtotal - line_sum
        if subtotal_delta != ZERO:
            issues.append({
                "code": "SUBTOTAL_MISMATCH",
                "message": f"Line items sum to {f(line_sum)} but stated subtotal is {f(subtotal)} (off by {f(subtotal_delta)})",
                "expected": str(line_sum), "actual": str(subtotal), "delta": str(subtotal_delta),
            })

    computed_total = None
    total_delta = None
    if effective_subtotal is not None:
        # Embedded (GST-inclusive) tax is already inside the subtotal, so it is not added again.
        computed_total = effective_subtotal + freight_v + (ZERO if tax_inclusive else tax_v)
        if grand_total is not None:
            total_delta = grand_total - computed_total
            if total_delta != ZERO:
                formula = (f"Subtotal {f(effective_subtotal)} (tax {f(tax_v)} included) + freight {f(freight_v)}"
                           if tax_inclusive else f"Subtotal {f(effective_subtotal)} + tax {f(tax_v)} + freight {f(freight_v)}")
                issues.append({
                    "code": "TOTAL_MISMATCH",
                    "message": (f"{formula} = {f(computed_total)}"
                                f" but invoice total is {f(grand_total)} (off by {f(total_delta)})"),
                    "expected": str(computed_total), "actual": str(grand_total), "delta": str(total_delta),
                })

    s = lambda d: None if d is None else str(d)  # noqa: E731
    return {
        "line_checks": line_checks,
        "line_sum": str(line_sum),
        "stated_subtotal": s(subtotal),
        "subtotal_delta": s(subtotal_delta),
        "tax_amount": str(tax_v),
        "tax_treatment": "embedded" if tax_inclusive and tax_v else ("separate" if tax_v else "none"),
        "shipping_freight": str(freight_v),
        "computed_total": s(computed_total),
        "stated_total": s(grand_total),
        "total_delta": s(total_delta),
        "issues": issues,
        "passed": not issues,
    }


async def run(ctx: RunContext) -> StageResult:
    data = ctx.extracted or {}
    missing = [f for f in MANDATORY if data.get(f) in (None, "")]

    grand_total = parse_money(data.get("grand_total"))
    if data.get("grand_total") and grand_total is None:
        missing.append("grand_total (unparseable)")
    if data.get("invoice_date") and parse_date(data.get("invoice_date")) is None:
        missing.append("invoice_date (unparseable)")
    if missing:
        ctx.flag("MISSING_FIELDS", Severity.REVIEW, STAGE, f"Mandatory fields missing: {', '.join(missing)}")

    ctx.lines = [
        {
            "sku": li.get("sku"),
            "description": li.get("description") or "",
            "qty": parse_qty(li.get("qty")),
            "unit_price": parse_money(li.get("unit_price")),
            "total": parse_money(li.get("total")),
        }
        for li in (data.get("line_items") or [])
    ]
    ctx.money = {
        "subtotal": parse_money(data.get("subtotal")),
        "tax_amount": parse_money(data.get("tax_amount")),
        "shipping_freight": parse_money(data.get("shipping_freight")),
        "grand_total": grand_total,
    }
    tax = ctx.money["tax_amount"]
    tax_inclusive = data.get("tax_inclusive") is True
    ctx.money["tax_inclusive"] = tax_inclusive
    # POs are issued net of GST (assumption A-tax): the amount that consumes a PO is the
    # invoice total minus its tax, whether that tax is added on top or embedded in the prices.
    ctx.money["po_amount"] = (grand_total - tax) if grand_total is not None and tax else grand_total
    audit = audit_math(ctx.lines, ctx.money["subtotal"], tax, ctx.money["shipping_freight"], grand_total,
                       tax_inclusive=tax_inclusive, currency=data.get("currency"))
    audit["missing_fields"] = missing
    audit["po_amount"] = None if ctx.money["po_amount"] is None else str(ctx.money["po_amount"])

    if tax is not None and tax != ZERO and grand_total is not None:
        base = grand_total - tax - (ctx.money["shipping_freight"] or ZERO)
        rate = (tax / base * 100).quantize(Decimal("0.01")) if base > ZERO else None
        audit["effective_tax_rate_pct"] = None if rate is None else str(rate)
        if tax < ZERO or rate is None or rate > MAX_TAX_RATE_PCT:
            ctx.flag("TAX_RATE_UNUSUAL", Severity.REVIEW, STAGE,
                     f"Tax {fmt_money(tax, data.get('currency'))} is {rate if rate is not None else 'n/a'}% of the taxable amount; "
                     f"expected between 0% and {MAX_TAX_RATE_PCT}%",
                     expected=f"0-{MAX_TAX_RATE_PCT}%", actual=f"{rate}%" if rate is not None else None)
    ctx.math_audit = audit
    for issue in audit["issues"]:
        ctx.flag(issue["code"], Severity.REVIEW, STAGE, issue["message"],
                 expected=issue["expected"], actual=issue["actual"], delta=issue["delta"])

    return StageResult(ctx.stage_status(STAGE), {k: v for k, v in audit.items() if k != "line_checks"})
