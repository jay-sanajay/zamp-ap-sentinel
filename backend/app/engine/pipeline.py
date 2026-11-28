"""Run orchestrator: executes the 6 stages, persists RunStageEvents, streams SSE events."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..database import SessionLocal
from ..models import InvoiceRun, RunStageEvent, RunStatus, StageStatus
from . import decision, dedup, extractor, ingest, matcher, validator
from .llm import notice_hook
from .context import RunContext, Severity, StageResult
from .events import publish

log = logging.getLogger("ap_sentinel.pipeline")

STAGES = [
    (1, "INGEST", "Ingestion & triage"),
    (2, "EXTRACT", "Multimodal extraction"),
    (3, "MATH_AUDIT", "Deterministic math & completeness"),
    (4, "VENDOR_DEDUP", "Vendor & duplicate check"),
    (5, "PO_MATCH", "PO matching & policy"),
    (6, "DECISION", "Decision & action drafting"),
]
_tasks: set[asyncio.Task] = set()


def start_pipeline(run_id: int, pdf_bytes: bytes, filename: str) -> asyncio.Task:
    task = asyncio.create_task(run_pipeline(run_id, pdf_bytes, filename))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return task


async def cancel_active_runs() -> None:
    tasks = [t for t in _tasks if not t.done()]
    for t in tasks:
        t.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)


async def _stage_begin(session: AsyncSession, run_id: int, idx: int, name: str, label: str) -> RunStageEvent:
    ev = RunStageEvent(run_id=run_id, stage_index=idx, stage_name=name, status=StageStatus.RUNNING, detail_json={})
    session.add(ev)
    await session.commit()
    await publish(run_id, {"type": "stage", "stage_index": idx, "stage_name": name, "label": label,
                           "status": StageStatus.RUNNING.value})
    return ev


async def _stage_end(session: AsyncSession, ev: RunStageEvent, label: str, result: StageResult, started: float,
                     ctx: RunContext, commit: bool = True) -> None:
    ev.status = result.status
    ev.detail_json = result.detail
    ev.duration_ms = int((time.perf_counter() - started) * 1000)
    if commit:
        await session.commit()
    await publish(ev.run_id, {
        "type": "stage", "stage_index": ev.stage_index, "stage_name": ev.stage_name, "label": label,
        "status": result.status.value, "duration_ms": ev.duration_ms, "detail": result.detail,
        "violations": [v.as_dict() for v in ctx.violations if v.stage == ev.stage_name],
        "running_cost_usd": str(ctx.cost.total_usd),
        "billing_tier": get_settings().billing_tier,
    })


def _skip_reason(ctx: RunContext, name: str) -> str | None:
    if name == "DECISION":
        return None
    if name != "INGEST" and ctx.extraction_mode is None:
        return "file could not be ingested"
    if name not in ("INGEST", "EXTRACT") and ctx.extracted is None:
        return "no extracted data"
    return None


INTERRUPTED_SUMMARY = ("Processing of this invoice was interrupted before a decision was reached. "
                       "No payment was approved and no PO balance was changed. "
                       "A person needs to review it or upload it again.")


async def run_pipeline(run_id: int, pdf_bytes: bytes, filename: str) -> None:
    """Run all stages. Whatever happens, the run ends in a terminal state and the UI gets a `complete` event."""

    async def notice(payload: dict) -> None:
        await publish(run_id, {"type": "notice", **payload})

    token = notice_hook.set(notice)
    try:
        await _run_pipeline(run_id, pdf_bytes, filename)
    except Exception as exc:  # last line of defence: never leave a run stuck in PROCESSING
        log.exception("pipeline crashed for run %s", run_id)
        await _fail_run(run_id, f"{exc.__class__.__name__}: {exc}")
    finally:
        notice_hook.reset(token)


async def _fail_run(run_id: int, error: str) -> None:
    violation = {"code": "SYSTEM_ERROR", "severity": "REVIEW", "stage": "PIPELINE",
                 "message": f"Pipeline error: {error}"[:500]}
    try:
        async with SessionLocal() as session:
            run = await session.get(InvoiceRun, run_id)
            if run is not None and run.status == RunStatus.PROCESSING:
                run.status = RunStatus.NEEDS_REVIEW
                run.auto_decided = True
                run.decision_summary = INTERRUPTED_SUMMARY
                run.rule_violations = [*(run.rule_violations or []), violation]
                await session.commit()
    except Exception:
        log.exception("could not mark run %s as failed", run_id)
    await publish(run_id, {
        "type": "complete", "status": RunStatus.NEEDS_REVIEW.value, "decision_summary": INTERRUPTED_SUMMARY,
        "confidence_score": None, "matched_po_number": None, "processing_time_ms": None, "total_cost_usd": None,
        "billing_tier": get_settings().billing_tier, "violations": [violation], "drafted_action_email": None,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    })


async def recover_interrupted_runs() -> int:
    """At startup: runs left PROCESSING by a crash or redeploy can never finish, so hand them to a human."""
    from sqlalchemy import select

    async with SessionLocal() as session:
        stuck = (await session.execute(select(InvoiceRun).where(InvoiceRun.status == RunStatus.PROCESSING))).scalars().all()
        for run in stuck:
            run.status = RunStatus.NEEDS_REVIEW
            run.auto_decided = True
            run.decision_summary = INTERRUPTED_SUMMARY
            run.rule_violations = [*(run.rule_violations or []), {
                "code": "SYSTEM_ERROR", "severity": "REVIEW", "stage": "PIPELINE",
                "message": "Server restarted while this invoice was processing"}]
        await session.commit()
        return len(stuck)


async def _run_pipeline(run_id: int, pdf_bytes: bytes, filename: str) -> None:
    t0 = time.perf_counter()
    ctx = RunContext(run_id=run_id, filename=filename, pdf_bytes=pdf_bytes)
    await publish(run_id, {"type": "run_started", "filename": filename,
                           "stages": [{"index": i, "name": n, "label": lbl} for i, n, lbl in STAGES]})
    async with SessionLocal() as session:
        outcome: dict[str, Any] | None = None
        for idx, name, label in STAGES:
            skip = _skip_reason(ctx, name)
            ev = await _stage_begin(session, run_id, idx, name, label)
            started = time.perf_counter()
            if skip:
                await _stage_end(session, ev, label, StageResult(StageStatus.WARNING, {"skipped": skip}), started, ctx)
                continue
            try:
                if name == "INGEST":
                    result = await ingest.run(ctx)
                elif name == "EXTRACT":
                    result = await extractor.run(ctx)
                elif name == "MATH_AUDIT":
                    result = await validator.run(ctx)
                elif name == "VENDOR_DEDUP":
                    result = await dedup.run(ctx, session)
                elif name == "PO_MATCH":
                    result = await matcher.run(ctx, session)
                else:
                    result, outcome = await decision.run(ctx, session)
            except Exception as exc:  # a broken stage must never leave a run stuck in PROCESSING
                log.exception("stage %s failed for run %s", name, run_id)
                await session.rollback()
                ctx.flag("SYSTEM_ERROR", Severity.REVIEW, name, f"{name} crashed: {exc.__class__.__name__}: {exc}")
                result = StageResult(StageStatus.FAILED, {"error": str(exc)})
                if name == "DECISION":
                    outcome = {"status": RunStatus.NEEDS_REVIEW, "confidence": None,
                               "summary": "The decision step failed; a person needs to review this invoice.",
                               "email": None, "drawdown": None}
            # Decision stage: stage row + run row + PO drawdown commit together (atomic).
            await _stage_end(session, ev, label, result, started, ctx, commit=(name != "DECISION"))

        run = await session.get(InvoiceRun, run_id)
        assert outcome is not None
        data = ctx.extracted or {}
        run.status = outcome["status"]
        run.auto_decided = True
        run.decision_summary = outcome["summary"]
        run.confidence_score = outcome["confidence"]
        run.extraction_mode = ctx.extraction_mode
        run.extracted_data = {**data, "field_confidence": ctx.field_confidence} if ctx.extracted else None
        run.matched_po_number = ctx.po_number
        run.math_audit = {**ctx.math_audit, "po_drawdown": outcome["drawdown"],
                          "cost_breakdown": ctx.cost.breakdown()} if ctx.math_audit else \
            {"po_drawdown": outcome["drawdown"], "cost_breakdown": ctx.cost.breakdown()}
        run.rule_violations = [v.as_dict() for v in ctx.violations]
        run.drafted_action_email = outcome["email"]
        run.vendor_id = ctx.vendor_id
        run.invoice_number = data.get("invoice_number")
        run.grand_total = ctx.money.get("grand_total")
        run.processing_time_ms = int((time.perf_counter() - t0) * 1000)
        run.total_cost_usd = ctx.cost.total_usd
        await session.commit()

        await publish(run_id, {
            "type": "complete",
            "status": run.status.value,
            "decision_summary": run.decision_summary,
            "confidence_score": run.confidence_score,
            "matched_po_number": run.matched_po_number,
            "processing_time_ms": run.processing_time_ms,
            "total_cost_usd": run.total_cost_usd,
            "billing_tier": get_settings().billing_tier,
            "violations": run.rule_violations,
            "drafted_action_email": run.drafted_action_email,
            "completed_at": datetime.now(timezone.utc).isoformat(),
        })
