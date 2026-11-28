"""Stage 2: Multimodal extraction with Gemini (structured JSON output, Pydantic schema)."""

from __future__ import annotations

from ..models import StageStatus
from .context import RunContext, Severity, StageResult
from .llm import LLMError, get_llm
from .schemas_llm import FIELD_NAMES

STAGE = "EXTRACT"
LOW_CONFIDENCE = 0.70
MANDATORY = ("vendor_name", "invoice_number", "invoice_date", "grand_total")


async def run(ctx: RunContext) -> StageResult:
    llm = get_llm()
    try:
        data, usage = await llm.extract_invoice(ctx.text or None, ctx.page_images)
    except LLMError as exc:
        ctx.flag("EXTRACTION_FAILED", Severity.REVIEW, STAGE, f"Extraction failed: {exc}")
        return StageResult(StageStatus.FAILED, {"error": str(exc)})
    ctx.cost.add(usage)

    conf_raw = data.pop("field_confidence", {}) or {}
    ctx.field_confidence = {f: max(0.0, min(1.0, float(conf_raw.get(f, 0.0)))) for f in FIELD_NAMES}
    ctx.extracted = data

    low = sorted(f for f in MANDATORY if ctx.field_confidence.get(f, 0.0) < LOW_CONFIDENCE and data.get(f))
    if low:
        ctx.flag("LOW_CONFIDENCE", Severity.REVIEW, STAGE,
                 f"Low extraction confidence on: {', '.join(low)}",
                 actual=", ".join(f"{f}={ctx.field_confidence[f]:.2f}" for f in low))

    found = sum(1 for f in FIELD_NAMES if data.get(f) not in (None, "", []))
    return StageResult(ctx.stage_status(STAGE), {
        "engine": llm.name,
        "model": usage.model,
        "fields_found": found,
        "line_items": len(data.get("line_items") or []),
        "vendor_name": data.get("vendor_name"),
        "invoice_number": data.get("invoice_number"),
        "po_number": data.get("po_number"),
        "grand_total": data.get("grand_total"),
        "field_confidence": ctx.field_confidence,
        "tokens": {"input": usage.input_tokens, "output": usage.output_tokens},
        "cost_usd": str(usage.cost_usd),  # paid-equivalent estimate (Free Tier: $0 actual)
    })
