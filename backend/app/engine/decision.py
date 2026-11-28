"""Stage 6: Deterministic decision, atomic PO drawdown, Gemini-written explanation + vendor email."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ..models import RunStatus, StageStatus
from ..money import fmt_money, to_money
from .context import RunContext, Severity, StageResult
from .drawdown import DrawdownConflict, apply_po_drawdown
from .llm import LLMError, OfflineLLM, get_llm

STAGE = "DECISION"
MANDATORY = ("vendor_name", "invoice_number", "invoice_date", "grand_total")


def apply_waivers(ctx: RunContext) -> list[str]:
    waived = []
    rules = ctx.policy.get("waive_rules") or set()
    for v in ctx.violations:
        if v.severity == Severity.REVIEW and v.code in rules:
            v.severity = Severity.INFO
            v.message += " (waived by learned policy)"
            waived.append(v.code)
    return waived


def decide(ctx: RunContext) -> RunStatus:
    if ctx.has(Severity.BLOCK):
        return RunStatus.REJECTED
    if ctx.has(Severity.REVIEW):
        return RunStatus.NEEDS_REVIEW
    return RunStatus.APPROVED


def confidence_score(ctx: RunContext) -> Decimal:
    if not ctx.field_confidence:
        return Decimal("0.00")
    vals = [Decimal(str(ctx.field_confidence.get(f, 0.0))) for f in MANDATORY]
    score = sum(vals) / Decimal(len(vals))
    if ctx.po_match_confidence is not None:
        score *= ctx.po_match_confidence
    return to_money(score * 100)


def narrative_facts(ctx: RunContext, status: RunStatus) -> dict[str, Any]:
    data = ctx.extracted or {}

    def shown(key: str) -> str | None:  # amounts reach the writer already formatted
        value = ctx.money.get(key)
        return None if value is None else fmt_money(value, data.get("currency"))

    return {
        "decision": status.value,
        "vendor": ctx.vendor_name or data.get("vendor_name"),
        "invoice_number": data.get("invoice_number"),
        "invoice_date": data.get("invoice_date"),
        "currency": data.get("currency"),
        "grand_total": shown("grand_total"),
        "po_number": ctx.po_number,
        "po_match_method": ctx.po_match_method,
        "tax": {"amount": shown("tax_amount"),
                "treatment": (ctx.math_audit or {}).get("tax_treatment"),
                "po_amount_net_of_tax": shown("po_amount")},
        "issues": [
            {k: v for k, v in viol.as_dict().items() if k in ("code", "severity", "message")}
            for viol in ctx.violations if viol.severity != Severity.INFO
        ],
    }


async def run(ctx: RunContext, session: AsyncSession) -> tuple[StageResult, dict[str, Any]]:
    waived = apply_waivers(ctx)
    status = decide(ctx)
    drawdown = None

    po_amount = ctx.money.get("po_amount", ctx.money.get("grand_total"))
    if status == RunStatus.APPROVED and not ctx.po_number:
        ctx.flag("NO_PO_MATCH", Severity.REVIEW, STAGE, "No PO matched; cannot auto-approve")
        status = RunStatus.NEEDS_REVIEW

    # The explanation is written before the PO is touched: an LLM call (which may back off for a long time
    # on rate limits) must never run while this transaction holds the database write lock.
    facts = narrative_facts(ctx, status)
    try:
        text, usage = await get_llm().write_narrative(facts)
        ctx.cost.add(usage)
        engine = usage.model
    except LLMError:
        text, _ = await OfflineLLM().write_narrative(facts)
        engine = "template_fallback"

    if status == RunStatus.APPROVED and ctx.po_number and po_amount is not None:
        try:
            drawdown = await apply_po_drawdown(
                session, ctx.po_number, po_amount,
                pct=ctx.policy["tolerance_pct"], abs_cap=ctx.policy["tolerance_abs"],
            )
        except DrawdownConflict as exc:  # another run consumed the balance meanwhile
            ctx.flag("PO_OVERDRAWN", Severity.REVIEW, STAGE, f"Drawdown refused at commit: {exc}")
            status = RunStatus.NEEDS_REVIEW
            text, _ = await OfflineLLM().write_narrative(narrative_facts(ctx, status))
            engine = "template_fallback"

    out = {
        "status": status,
        "confidence": confidence_score(ctx),
        "summary": text.get("manager_summary"),
        "email": text.get("vendor_email") if status != RunStatus.APPROVED else None,
        "drawdown": drawdown,
    }
    stage_status = {RunStatus.APPROVED: StageStatus.PASSED, RunStatus.NEEDS_REVIEW: StageStatus.WARNING,
                    RunStatus.REJECTED: StageStatus.FAILED}[status]
    return StageResult(stage_status, {
        "decision": status.value,
        "confidence_score": str(out["confidence"]),
        "blocking": [v.code for v in ctx.violations if v.severity == Severity.BLOCK],
        "review": [v.code for v in ctx.violations if v.severity == Severity.REVIEW],
        "waived_by_policy": waived,
        "po_drawdown": drawdown,
        "narrative_engine": engine,
    }), out
