"""Stage 5: PO matching (explicit or Gemini-assisted implicit), split-PO drawdown, variance."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import POStatus, PurchaseOrder, StageStatus
from ..money import fmt_money, to_money
from .context import RunContext, Severity, StageResult
from .dedup import normalize_name
from .llm import LLMError, get_llm
from .policy import load_policy, policy_for_display
from .reconcile import build_reconciliation
from .validator import parse_date

STAGE = "PO_MATCH"
ZERO = Decimal("0.00")
HUNDRED = Decimal("100")
MIN_MATCH_CONFIDENCE = Decimal("0.70")


def allowed_tolerance(base: Decimal, pct: Decimal, abs_cap: Decimal) -> Decimal:
    """min(pct% of base, absolute cap), to the cent."""
    return min(to_money(base * pct / HUNDRED), to_money(abs_cap))


def check_drawdown(po_total: Decimal, invoiced_to_date: Decimal, amount: Decimal,
                   pct: Decimal, abs_cap: Decimal) -> dict[str, Any]:
    """Split-billing guard: invoiced_to_date + amount <= po_total + tolerance."""
    tolerance = allowed_tolerance(po_total, pct, abs_cap)
    ceiling = po_total + tolerance
    projected = invoiced_to_date + amount
    over = projected - ceiling
    return {
        "po_total": str(po_total),
        "invoiced_to_date": str(invoiced_to_date),
        "this_invoice": str(amount),
        "projected_invoiced": str(projected),
        "tolerance": str(tolerance),
        "ceiling": str(ceiling),
        "remaining_before": str(po_total - invoiced_to_date),
        "remaining_after": str(po_total - projected),
        "over_ceiling_by": str(over) if over > ZERO else "0.00",
        "passed": projected <= ceiling,
    }


def _match_po_line(li: dict, po_lines: list[dict]) -> dict | None:
    if li.get("sku"):
        for pl in po_lines:
            if pl["sku"] == li["sku"]:
                return pl
    desc = normalize_name(li.get("description") or "")
    best, best_score = None, 0.0
    from difflib import SequenceMatcher

    for pl in po_lines:
        score = SequenceMatcher(None, desc, normalize_name(pl["description"])).ratio()
        if score > best_score:
            best, best_score = pl, score
    return best if best_score >= 0.75 else None


def check_variance(lines: list[dict], po_lines: list[dict], freight: Decimal | None,
                   pct: Decimal, abs_cap: Decimal, max_freight_abs: Decimal, *,
                   embedded_tax: Decimal | None = None, remaining: Decimal | None = None) -> dict[str, Any]:
    """Price + freight variance vs PO pricing. Tolerance = min(pct%, abs) of PO-priced value.

    embedded_tax: GST included in the line prices; removed so goods compare net-of-tax with the PO.
    remaining: the PO's open balance, used to recognise a bundled invoice (see below).
    """
    per_line, unmatched = [], []
    expected_value = ZERO
    invoiced_value = ZERO
    bundled = None
    for i, li in enumerate(lines, start=1):
        pl = _match_po_line(li, po_lines)
        total = li.get("total") or ZERO
        if pl is None:
            unmatched.append({"line": i, "description": li.get("description"), "amount": str(total)})
            continue
        po_unit = Decimal(str(pl["unit_price"]))
        qty = li.get("qty") if li.get("qty") is not None else Decimal(str(pl["qty"]))
        expected = to_money(qty * po_unit)
        expected_value += expected
        invoiced_value += total
        per_line.append({
            "line": i, "po_sku": pl["sku"], "qty": str(qty), "po_unit_price": str(po_unit),
            "invoice_unit_price": str(li.get("unit_price")) if li.get("unit_price") is not None else None,
            "expected": str(expected), "invoiced": str(total), "variance": str(total - expected),
        })
    # Bundled billing: the vendor collapsed the PO's itemised lines into one or two summary lines, so no
    # line maps to a PO line. Accept that only when the bundled goods value matches the whole PO (or its
    # open balance) within tolerance; otherwise the lines stay unmatched and go to review.
    if unmatched and not per_line:
        bundle_value = sum((Decimal(u["amount"]) for u in unmatched), ZERO) - (embedded_tax or ZERO)
        po_value = sum((to_money(Decimal(str(pl["qty"])) * Decimal(str(pl["unit_price"]))) for pl in po_lines), ZERO)
        for label, target in (("full PO", po_value), ("open PO balance", remaining)):
            if target is not None and target > ZERO and abs(bundle_value - target) <= allowed_tolerance(target, pct, abs_cap):
                bundled = {"matched_against": label, "po_value": str(target), "bundled_lines": len(unmatched),
                           "invoiced_net": str(bundle_value)}
                expected_value, invoiced_value = target, bundle_value + (embedded_tax or ZERO)
                unmatched = []
                break
    freight_v = freight or ZERO
    freight_excess = max(freight_v - max_freight_abs, ZERO)
    invoiced_value -= embedded_tax or ZERO
    goods_variance = invoiced_value - expected_value
    total_variance = goods_variance + freight_excess
    tolerance = allowed_tolerance(expected_value, pct, abs_cap)
    return {
        "lines": per_line,
        "unmatched_lines": unmatched,
        "po_priced_value": str(expected_value),
        "invoiced_value": str(invoiced_value),
        "goods_variance": str(goods_variance),
        "freight": str(freight_v),
        "freight_allowance": str(max_freight_abs),
        "freight_excess": str(freight_excess),
        "total_variance": str(total_variance),
        "tolerance": str(tolerance),
        "within_tolerance": abs(total_variance) <= tolerance,
        "bundled": bundled,
        "embedded_tax_removed": str(embedded_tax) if embedded_tax else None,
    }


def normalize_po_number(raw: str | None) -> list[str]:
    if not raw:
        return []
    s = raw.strip().upper().replace(" ", "")
    cands = [s]
    digits = re.sub(r"^(PO|P\.O\.|PURCHASEORDER)[-#:]?", "", s)
    if digits != s:
        cands.append(f"PO-{digits}")
    if not s.startswith("PO"):
        cands.append(f"PO-{s}")
    return list(dict.fromkeys(cands))


def _po_brief(po: PurchaseOrder) -> dict[str, Any]:
    return {
        "po_number": po.po_number, "currency": po.currency, "total_amount": str(po.total_amount),
        "remaining_amount": str(po.remaining_amount), "issue_date": po.issue_date.isoformat(),
        "expiry_date": po.expiry_date.isoformat(), "line_items": po.line_items,
    }


async def run(ctx: RunContext, session: AsyncSession) -> StageResult:
    data = ctx.extracted or {}
    detail: dict[str, Any] = {}
    po: PurchaseOrder | None = None

    # 1. explicit reference
    for cand in normalize_po_number(data.get("po_number")):
        po = (await session.execute(select(PurchaseOrder).where(PurchaseOrder.po_number == cand))).scalar_one_or_none()
        if po:
            ctx.po_match_method, ctx.po_match_confidence = "EXPLICIT", Decimal("1.00")
            break
    if data.get("po_number") and po is None:
        ctx.flag("PO_NOT_FOUND", Severity.INFO, STAGE,
                 f"Referenced PO '{data.get('po_number')}' does not exist; trying implicit match")

    # 2. implicit (semantic) match among this vendor's open POs
    if po is None:
        if ctx.vendor_id is None:
            ctx.flag("NO_PO_MATCH", Severity.REVIEW, STAGE, "No PO reference and vendor unresolved; cannot match")
        else:
            candidates = list((await session.execute(
                select(PurchaseOrder).where(PurchaseOrder.vendor_id == ctx.vendor_id,
                                            PurchaseOrder.status != POStatus.CLOSED)
            )).scalars())
            detail["implicit_candidates"] = [c.po_number for c in candidates]
            if not candidates:
                ctx.flag("NO_PO_MATCH", Severity.REVIEW, STAGE, f"No open POs exist for {ctx.vendor_name}")
            else:
                invoice_view = {k: data.get(k) for k in
                                ("vendor_name", "invoice_number", "invoice_date", "currency", "line_items",
                                 "subtotal", "grand_total")}
                try:
                    result, usage = await get_llm().match_po(invoice_view, [_po_brief(c) for c in candidates])
                    ctx.cost.add(usage)
                except LLMError as exc:
                    result = {"po_number": None, "confidence": 0, "reasoning": f"matcher error: {exc}"}
                by_num = {c.po_number: c for c in candidates}
                chosen = by_num.get((result.get("po_number") or "").strip().upper())
                conf = to_money(str(result.get("confidence") or 0))
                detail["implicit_match"] = {**result, "verified_candidate": chosen is not None}
                if chosen is None:
                    ctx.flag("NO_PO_MATCH", Severity.REVIEW, STAGE,
                             f"Could not infer a PO from {len(candidates)} open candidate(s): {result.get('reasoning')}")
                else:
                    po = chosen
                    ctx.po_match_method, ctx.po_match_confidence = "IMPLICIT_LLM", conf
                    if conf < MIN_MATCH_CONFIDENCE:
                        ctx.flag("LOW_CONFIDENCE", Severity.REVIEW, STAGE,
                                 f"Implicit match to {po.po_number} has low confidence ({conf})",
                                 expected=str(MIN_MATCH_CONFIDENCE), actual=str(conf))

    ctx.policy = await load_policy(session, ctx.vendor_id)
    detail["policy"] = policy_for_display(ctx.policy)

    if po is None:
        return StageResult(ctx.stage_status(STAGE), detail)

    ctx.po_number = po.po_number
    detail["po"] = {"po_number": po.po_number, "method": ctx.po_match_method,
                    "confidence": str(ctx.po_match_confidence), "status": po.status.value}

    if ctx.vendor_id is not None and po.vendor_id != ctx.vendor_id:
        ctx.flag("PO_VENDOR_MISMATCH", Severity.REVIEW, STAGE,
                 f"{po.po_number} belongs to a different vendor than the invoice issuer")
    if po.status == POStatus.CLOSED:
        ctx.flag("PO_CLOSED", Severity.BLOCK, STAGE,
                 f"{po.po_number} is CLOSED (fully invoiced {fmt_money(po.invoiced_amount_to_date, po.currency)} "
                 f"of {fmt_money(po.total_amount, po.currency)})")
    inv_date = parse_date(data.get("invoice_date"))
    if inv_date and inv_date > po.expiry_date:
        ctx.flag("PO_EXPIRED", Severity.REVIEW, STAGE,
                 f"{po.po_number} expired {po.expiry_date.isoformat()}, invoice dated {inv_date.isoformat()}",
                 expected=f"<= {po.expiry_date.isoformat()}", actual=inv_date.isoformat())
    if data.get("currency") and data["currency"].upper() != po.currency:
        ctx.flag("CURRENCY_MISMATCH", Severity.REVIEW, STAGE,
                 f"Invoice currency {data['currency']} differs from PO currency {po.currency}",
                 expected=po.currency, actual=data["currency"])

    pct, abs_cap = ctx.policy["tolerance_pct"], ctx.policy["tolerance_abs"]
    grand_total = ctx.money.get("grand_total")
    po_amount = ctx.money.get("po_amount", grand_total)
    if po_amount is not None and po.status != POStatus.CLOSED:
        dd = check_drawdown(po.total_amount, po.invoiced_amount_to_date, po_amount, pct, abs_cap)
        if po_amount != grand_total:
            dd["net_of_tax"] = True
        detail["drawdown"] = dd
        if not dd["passed"]:
            ctx.flag("PO_OVERDRAWN", Severity.REVIEW, STAGE,
                     (f"{po.po_number}: already invoiced {fmt_money(dd['invoiced_to_date'], po.currency)} + this invoice "
                      f"{fmt_money(dd['this_invoice'], po.currency)} = {fmt_money(dd['projected_invoiced'], po.currency)}, "
                      f"exceeds PO ceiling {fmt_money(dd['ceiling'], po.currency)} by "
                      f"{fmt_money(dd['over_ceiling_by'], po.currency)}"),
                     expected=f"<= {dd['ceiling']}", actual=dd["projected_invoiced"], delta=dd["over_ceiling_by"])

    if ctx.lines:
        embedded_tax = ctx.money.get("tax_amount") if ctx.money.get("tax_inclusive") else None
        var = check_variance(ctx.lines, po.line_items, ctx.money.get("shipping_freight"), pct, abs_cap,
                             ctx.policy["max_freight_abs"], embedded_tax=embedded_tax,
                             remaining=po.total_amount - po.invoiced_amount_to_date)
        detail["variance"] = var
        detail["reconciliation"] = build_reconciliation(
            lines=ctx.lines, po_number=po.po_number, currency=po.currency, method=ctx.po_match_method,
            po_total=po.total_amount, po_lines=po.line_items, invoiced_to_date=po.invoiced_amount_to_date,
            po_closed=po.status == POStatus.CLOSED, variance=var, drawdown=detail.get("drawdown"),
            match_line=_match_po_line)
        # Pricing the billed quantity at the PO rate hides over-quantity, so it is checked on its own.
        for over in (f for f in detail["reconciliation"]["flags"] if f["kind"] == "QTY_OVER"):
            ctx.flag("QTY_OVERBILLED", Severity.REVIEW, STAGE,
                     f"{over['label']} against {po.po_number} (worth {fmt_money(over['amount'], po.currency)})",
                     delta=over["amount"])
        ctx.math_audit["po_variance"] = var["total_variance"]
        for um in var["unmatched_lines"]:
            ctx.flag("UNMATCHED_LINE", Severity.REVIEW, STAGE,
                     f"Line {um['line']} '{um['description']}' ({fmt_money(um['amount'], po.currency)}) is not on {po.po_number}")
        if not var["within_tolerance"]:
            freight_driven = Decimal(var["goods_variance"]) == ZERO and Decimal(var["freight_excess"]) > ZERO
            ctx.flag("FREIGHT_VARIANCE" if freight_driven else "PRICE_VARIANCE", Severity.REVIEW, STAGE,
                     (f"Variance vs PO pricing is {fmt_money(var['total_variance'], po.currency)} "
                      f"(goods {fmt_money(var['goods_variance'], po.currency)}, freight excess "
                      f"{fmt_money(var['freight_excess'], po.currency)}); allowed tolerance is "
                      f"{fmt_money(var['tolerance'], po.currency)}"),
                     expected=f"<= {var['tolerance']}", actual=var["total_variance"], delta=var["total_variance"])

    limit = ctx.policy.get("auto_approve_limit")
    if limit is not None and grand_total is not None and grand_total > limit:
        ctx.flag("ABOVE_AUTO_APPROVE_LIMIT", Severity.REVIEW, STAGE,
                 f"Total {fmt_money(grand_total, po.currency)} exceeds the learned auto-approve limit "
                 f"{fmt_money(limit, po.currency)}",
                 expected=f"<= {limit}", actual=str(grand_total))

    return StageResult(ctx.stage_status(STAGE), detail)
