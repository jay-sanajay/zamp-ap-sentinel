"""Line-by-line invoice vs. PO reconciliation, for the reviewer's diff table. Pure Decimal, display only.

The decision itself is made by matcher.check_variance / check_drawdown; this module explains those same
numbers per line so a non-technical AP manager can see the discrepancy at a glance.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ..money import fmt_money, to_money

ZERO = Decimal("0.00")


def _s(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def build_reconciliation(*, lines: list[dict[str, Any]], po_number: str, currency: str, method: str | None,
                         po_total: Decimal, po_lines: list[dict[str, Any]], invoiced_to_date: Decimal,
                         po_closed: bool, variance: dict[str, Any], drawdown: dict[str, Any] | None,
                         match_line) -> dict[str, Any]:
    """`match_line(invoice_line, po_lines)` is the same matcher the decision used."""
    embedded = Decimal(variance["embedded_tax_removed"]) if variance.get("embedded_tax_removed") else None
    bundled = variance.get("bundled")
    rows: list[dict[str, Any]] = []
    flags: list[dict[str, Any]] = []
    billed_skus: set[str] = set()

    def money(value: Decimal) -> str:
        return fmt_money(value, currency)

    def flag(kind: str, label: str, amount: Decimal | None, severity: str) -> None:
        flags.append({"kind": kind, "label": label, "amount": _s(amount), "severity": severity})

    for number, li in enumerate(lines, start=1):
        pl = None if bundled else match_line(li, po_lines)
        qty, unit, total = li.get("qty"), li.get("unit_price"), li.get("total")
        row: dict[str, Any] = {
            "line": number, "sku": li.get("sku"), "description": li.get("description"),
            "invoice_qty": _s(qty), "invoice_unit_price": _s(unit), "invoice_total": _s(total),
            "po_sku": None, "po_qty": None, "po_unit_price": None, "po_line_total": None,
            "expected": None, "variance": None, "status": "NOT_ON_PO", "note": "Not on this PO",
        }
        if bundled:
            row.update(status="BUNDLED", note=f"Summary line matched to the {bundled['matched_against']}")
        elif pl is not None:
            billed_skus.add(pl["sku"])
            po_qty, po_unit = Decimal(str(pl["qty"])), to_money(str(pl["unit_price"]))
            billed_qty = qty if qty is not None else po_qty
            expected = to_money(billed_qty * po_unit)
            row.update(po_sku=pl["sku"], po_qty=str(po_qty), po_unit_price=str(po_unit),
                       po_line_total=str(to_money(po_qty * po_unit)), expected=str(expected))
            compared = total or ZERO
            if embedded and len(lines) == 1:
                compared -= embedded
            if embedded and len(lines) > 1:
                row.update(status="TAX_INCLUDED", note="Price includes GST; compared on the net total below")
            else:
                diff = compared - expected
                row["variance"] = str(diff)
                if billed_qty > po_qty:
                    over = billed_qty - po_qty
                    excess = compared - to_money(po_qty * po_unit)  # against everything the PO line allows
                    row.update(expected=row["po_line_total"], variance=str(excess))
                    row.update(status="QTY_OVER", note=f"Quantity overbilled by {over}")
                    flag("QTY_OVER", f"Line {number}: quantity overbilled by {over}",
                         to_money(over * po_unit), "REVIEW")
                elif diff > ZERO:
                    row.update(status="PRICE_OVER", note=f"{money(diff)} above PO price")
                    flag("PRICE_OVER", f"Line {number}: +{money(diff)} above PO price", diff, "REVIEW")
                elif diff < ZERO:
                    row.update(status="PRICE_UNDER", note=f"{money(-diff)} below PO price")
                else:
                    note = "Matches PO price" if billed_qty == po_qty else "Matches PO price (partial quantity)"
                    if embedded:
                        note = "Matches PO price net of GST"
                    row.update(status="MATCH", note=note)
        if row["status"] == "NOT_ON_PO":
            flag("NOT_ON_PO", f"Line {number}: {money(total or ZERO)} is not on {po_number}", total, "REVIEW")
        rows.append(row)

    not_billed = [] if bundled else [
        {"sku": pl["sku"], "description": pl["description"], "po_qty": str(pl["qty"]),
         "po_unit_price": str(pl["unit_price"]), "po_line_total": str(pl["total"])}
        for pl in po_lines if pl["sku"] not in billed_skus
    ]

    freight = Decimal(variance["freight"])
    excess = Decimal(variance["freight_excess"])
    if excess > ZERO:
        within = variance["within_tolerance"]
        flag("FREIGHT", f"+{money(excess)} freight variance" + (" (within tolerance)" if within else ""),
             excess, "INFO" if within else "REVIEW")
    elif freight > ZERO:
        flag("FREIGHT_ALLOWED", f"{money(freight)} freight covered by a learned policy", freight, "OK")

    remaining_before = po_total - invoiced_to_date
    if po_closed:
        flag("PO_CLOSED", f"{po_number} is closed: no budget left to bill against", None, "BLOCK")
    elif drawdown and not drawdown["passed"]:
        over = Decimal(drawdown["over_ceiling_by"])
        flag("OVER_BUDGET", f"Exceeds the remaining PO budget by {money(over)} (after tolerance)", over, "BLOCK")

    return {
        "po_number": po_number,
        "currency": currency,
        "match_method": method,
        "po_total": str(po_total),
        "remaining_before": str(remaining_before),
        "this_invoice": drawdown["this_invoice"] if drawdown else None,
        "remaining_after": drawdown["remaining_after"] if drawdown else None,
        "lines": rows,
        "not_billed": not_billed,
        "freight": str(freight),
        "freight_allowance": variance["freight_allowance"],
        "freight_excess": str(excess),
        "po_priced_value": variance["po_priced_value"],
        "invoiced_value": variance["invoiced_value"],
        "goods_variance": variance["goods_variance"],
        "total_variance": variance["total_variance"],
        "tolerance": variance["tolerance"],
        "within_tolerance": variance["within_tolerance"],
        "embedded_tax": _s(embedded),
        "bundled": bundled,
        "flags": flags,
    }
