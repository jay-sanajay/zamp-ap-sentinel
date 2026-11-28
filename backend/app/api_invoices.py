"""Invoice processing, HITL review, policy memory, and metrics endpoints."""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sse_starlette.sse import EventSourceResponse

from .config import get_settings
from .database import _json_default, get_session
from .engine import events
from .engine.costs import COST_QUANT
from .engine.drawdown import DrawdownConflict, apply_po_drawdown
from .engine.email_intake import EmailIntakeError, is_email, parse_email
from .engine.validator import parse_money
from .engine.ingest import IngestError, sha256, validate_pdf_bytes
from .engine.llm import LLMError, get_llm
from .engine.pipeline import STAGES, start_pipeline
from .engine.policy import clean_override, load_policy
from .models import InvoiceRun, PolicyFeedbackRule, RunStageEvent, RunStatus, StageStatus, Vendor
from .money import to_money

router = APIRouter(prefix="/api")


class ExactJSONResponse(JSONResponse):
    """Money (Decimal) is rendered as exact strings, never coerced to float."""

    def render(self, content: Any) -> bytes:
        return json.dumps(content, default=_json_default, ensure_ascii=False).encode("utf-8")


def ok(content: Any, status_code: int = 200) -> ExactJSONResponse:
    return ExactJSONResponse(content, status_code=status_code)
settings = get_settings()


# ----------------------------------------------------------------- serialisers

def _run_summary(r: InvoiceRun) -> dict[str, Any]:
    data = r.extracted_data or {}
    return {
        "id": r.id,
        "filename": r.filename,
        "uploaded_at": r.uploaded_at,
        "status": r.status.value,
        "vendor_id": r.vendor_id,
        "vendor_name": data.get("vendor_name"),
        "invoice_number": r.invoice_number,
        "grand_total": r.grand_total,
        "currency": data.get("currency"),
        "matched_po_number": r.matched_po_number,
        "confidence_score": r.confidence_score,
        "extraction_mode": r.extraction_mode.value if r.extraction_mode else None,
        "processing_time_ms": r.processing_time_ms,
        "total_cost_inr": r.total_cost_inr,  # paid-equivalent estimate
        "billing_tier": settings.billing_tier,
        "auto_decided": r.auto_decided,
        "violation_count": len([v for v in (r.rule_violations or []) if v.get("severity") != "INFO"]),
        "variance": (r.math_audit or {}).get("po_variance"),
        "intake": r.intake or {"channel": "upload"},
        "superseded_by": r.superseded_by,
    }


def _run_detail(r: InvoiceRun) -> dict[str, Any]:
    return {
        **_run_summary(r),
        "file_hash": r.file_hash,
        "has_pdf": (settings.storage_dir / f"{r.file_hash}.pdf").exists(),
        "decision_summary": r.decision_summary,
        "extracted_data": r.extracted_data,
        "math_audit": r.math_audit,
        "rule_violations": r.rule_violations or [],
        "drafted_action_email": r.drafted_action_email,
        "resolved_by": r.resolved_by,
        "resolved_at": r.resolved_at,
        "resolution_note": r.resolution_note,
        "reconciliation": next((e.detail_json.get("reconciliation") for e in r.stage_events
                                if e.stage_name == "PO_MATCH" and e.detail_json), None),
        "stages": [
            {
                "stage_index": e.stage_index, "stage_name": e.stage_name, "status": e.status.value,
                "detail": e.detail_json, "duration_ms": e.duration_ms, "created_at": e.created_at,
            }
            for e in r.stage_events
        ],
    }


async def _get_run(session: AsyncSession, run_id: int) -> InvoiceRun:
    run = (await session.execute(
        select(InvoiceRun).options(selectinload(InvoiceRun.stage_events)).where(InvoiceRun.id == run_id)
        .execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if run is None:
        raise HTTPException(404, f"Run {run_id} not found")
    return run


# ----------------------------------------------------------------- invoices

async def _create_run(session: AsyncSession, data: bytes, filename: str, intake: dict) -> InvoiceRun:
    digest = sha256(data)
    settings.storage_dir.mkdir(parents=True, exist_ok=True)
    (settings.storage_dir / f"{digest}.pdf").write_bytes(data)
    run = InvoiceRun(filename=filename, file_hash=digest, status=RunStatus.PROCESSING, intake=intake)
    session.add(run)
    await session.commit()
    events.reset_channel(run.id)
    start_pipeline(run.id, data, run.filename)
    return run


async def _start_run(session: AsyncSession, data: bytes, filename: str, source: str) -> ExactJSONResponse:
    """Single entry point for manual uploads, demo samples and emails: identical pipeline, no mocks."""
    if is_email(filename, None):
        return await _start_email_runs(session, data, filename, source)
    try:
        validate_pdf_bytes(data)
    except IngestError as exc:
        raise HTTPException(422, str(exc)) from exc
    run = await _create_run(session, data, filename, {"channel": source})
    return ok({"run_id": run.id, "run_ids": [run.id], "status": run.status.value, "file_hash": run.file_hash,
               "source": source, "stream_url": f"/api/invoices/{run.id}/stream"}, 202)


async def _start_email_runs(session: AsyncSession, raw: bytes, filename: str, source: str) -> ExactJSONResponse:
    """One run per PDF attachment. All attachments are validated before any run starts."""
    try:
        mail = parse_email(raw)
        for att in mail.attachments:
            try:
                validate_pdf_bytes(att.data)
            except IngestError as exc:
                raise EmailIntakeError(f"Attachment '{att.filename}': {exc}") from exc
    except EmailIntakeError as exc:
        raise HTTPException(422, str(exc)) from exc
    runs = []
    for i, att in enumerate(mail.attachments, start=1):
        intake = {**mail.intake(att.filename, i), "email_file": filename, "via": source}
        runs.append(await _create_run(session, att.data, att.filename, intake))
    first = runs[0]
    return ok({"run_id": first.id, "run_ids": [r.id for r in runs], "status": first.status.value,
               "file_hash": first.file_hash, "source": "email", "email": {"from": mail.sender, "subject": mail.subject},
               "stream_url": f"/api/invoices/{first.id}/stream"}, 202)


ALLOWED_UPLOAD_TYPES = {"application/pdf", "application/x-pdf", "application/octet-stream", ""}


@router.post("/invoices/upload", status_code=202)
async def upload_invoice(file: UploadFile = File(...), session: AsyncSession = Depends(get_session)):
    limit = settings.max_upload_mb * 1024 * 1024
    name = file.filename or "invoice.pdf"
    emailed = is_email(name, file.content_type)
    if emailed and not name.lower().endswith(".eml"):
        name = f"{name}.eml"
    if not emailed and (not name.lower().endswith(".pdf") or (file.content_type or "") not in ALLOWED_UPLOAD_TYPES):
        raise HTTPException(415, "Only PDF invoices or forwarded emails (.eml) are accepted "
                                 f"(got '{name}', {file.content_type or 'no type'})")
    data = await file.read(limit + 1)  # never buffer more than the limit
    if len(data) > limit:
        raise HTTPException(413, f"File exceeds the {settings.max_upload_mb} MB limit")
    return await _start_run(session, data, name, "upload")


# ----------------------------------------------------------------- demo samples

SAMPLE_HIGHLIGHTS = {
    "01_": ("Happy Path", "happy"),
    "02_": ("Near-Duplicate Fraud", "fraud"),
    "03_": ("Split-PO (2nd half)", "split"),
    "04_": ("Implicit PO", "implicit"),
    "05_": ("Closed PO", None),
    "06_": ("Suspended Vendor", None),
    "07_": ("Corrupt Math", "math"),
    "08_": ("Freight Variance", "freight"),
    "09_": ("Scanned (Vision OCR)", "scanned"),
    "10_": ("Freight Follow-up (after rule)", "freight2"),
    "11_": ("Bundled + GST", "tax"),
    "12_": ("GST-Inclusive", "vat"),
    "13_": ("Email: No Invoice # / Date", "email"),
}


def _samples() -> list[dict[str, Any]]:
    folder = settings.samples_dir
    manifest = {}
    if (folder / "manifest.json").exists():
        manifest = {m["file"]: m for m in json.loads((folder / "manifest.json").read_text())}
    out = []
    paths = sorted([*folder.glob("*.pdf"), *folder.glob("*.eml")]) if folder.exists() else []
    for path in paths:
        label, tag = next((v for k, v in SAMPLE_HIGHLIGHTS.items() if path.name.startswith(k)),
                          (path.stem.replace("_", " "), None))
        m = manifest.get(path.name, {})
        out.append({
            "name": path.name, "label": label, "highlight": tag is not None, "tag": tag,
            "expected": m.get("expected"), "scenario": m.get("scenario"), "bytes": path.stat().st_size,
        })
    return out


@router.get("/samples")
async def list_samples():
    return ok(_samples())


@router.post("/samples/{sample_name}/run", status_code=202)
async def run_sample(sample_name: str, session: AsyncSession = Depends(get_session)):
    known = {s["name"] for s in _samples()}
    if sample_name not in known:  # whitelist: blocks path traversal
        raise HTTPException(404, f"Unknown sample '{sample_name}'")
    data = (settings.samples_dir / sample_name).read_bytes()
    return await _start_run(session, data, sample_name, "sample")


@router.get("/invoices/{run_id}/stream")
async def stream_run(run_id: int, session: AsyncSession = Depends(get_session)):
    run = await _get_run(session, run_id)

    async def from_bus():
        async for ev in events.subscribe(run_id):
            yield {"event": ev.get("type", "message"), "data": events.to_json(ev)}

    async def from_db():
        labels = {n: lbl for _, n, lbl in STAGES}
        for e in run.stage_events:
            yield {"event": "stage", "data": events.to_json({
                "run_id": run_id, "type": "stage", "stage_index": e.stage_index, "stage_name": e.stage_name,
                "label": labels.get(e.stage_name, e.stage_name), "status": e.status.value,
                "duration_ms": e.duration_ms, "detail": e.detail_json, "replay": True})}
        yield {"event": "complete", "data": events.to_json({
            "run_id": run_id, "type": "complete", "status": run.status.value,
            "decision_summary": run.decision_summary, "confidence_score": run.confidence_score,
            "matched_po_number": run.matched_po_number, "processing_time_ms": run.processing_time_ms,
            "total_cost_inr": run.total_cost_inr, "violations": run.rule_violations or [],
            "drafted_action_email": run.drafted_action_email, "replay": True})}

    live = events.has_channel(run_id) or run.status == RunStatus.PROCESSING
    # X-Accel-Buffering: stop reverse proxies (Render, nginx) from buffering the stream
    return EventSourceResponse(from_bus() if live else from_db(), ping=15,
                               headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/invoices")
async def list_invoices(status: RunStatus | None = None, limit: int = Query(100, le=500),
                        session: AsyncSession = Depends(get_session)):
    stmt = select(InvoiceRun).order_by(InvoiceRun.id.desc()).limit(limit)
    if status:
        stmt = stmt.where(InvoiceRun.status == status)
    return ok([_run_summary(r) for r in (await session.execute(stmt)).scalars()])


@router.get("/invoices/{run_id}")
async def get_invoice(run_id: int, session: AsyncSession = Depends(get_session)):
    return ok(_run_detail(await _get_run(session, run_id)))


@router.get("/invoices/{run_id}/pdf")
async def get_invoice_pdf(run_id: int, session: AsyncSession = Depends(get_session)):
    run = await _get_run(session, run_id)
    path = settings.storage_dir / f"{run.file_hash}.pdf"
    if not path.exists():
        raise HTTPException(404, "Original PDF is not stored for this run (seeded historical record)")
    return FileResponse(path, media_type="application/pdf", filename=run.filename,
                        content_disposition_type="inline")


class ResolveIn(BaseModel):
    action: Literal["APPROVE", "REJECT"]
    reviewer: str = "ap.reviewer"
    note: str | None = None
    policy_rule: str | None = Field(None, description="Plain-English rule to remember for future runs")
    policy_scope: Literal["VENDOR", "GLOBAL"] = "VENDOR"


async def _parse_rule(session: AsyncSession, run: InvoiceRun, text: str, scope: str):
    if scope == "VENDOR" and run.vendor_id is None:
        raise HTTPException(422, "This invoice has no recognised vendor; apply the rule to all vendors instead")
    vendor_id = run.vendor_id if scope == "VENDOR" else None
    vendor = await session.get(Vendor, vendor_id) if vendor_id else None
    try:
        parsed, usage = await get_llm().parse_policy(text, vendor.legal_name if vendor else None)
    except LLMError as exc:
        raise HTTPException(502, f"Could not parse policy rule: {exc}") from exc
    return vendor_id, clean_override(parsed), usage


async def _store_rule(session: AsyncSession, run: InvoiceRun, text: str, reviewer: str, parsed_rule) -> dict:
    vendor_id, override, usage = parsed_rule
    rule = PolicyFeedbackRule(vendor_id=vendor_id, rule_text=text, structured_override=override,
                              created_by=reviewer, active=True)
    session.add(rule)
    run.total_cost_inr = ((run.total_cost_inr or Decimal("0")) + usage.cost_inr).quantize(COST_QUANT)
    await session.flush()
    return {"id": rule.id, "vendor_id": vendor_id, "structured_override": override}


class PolicyIn(BaseModel):
    policy_rule: str = Field(min_length=3, max_length=500)
    policy_scope: Literal["VENDOR", "GLOBAL"] = "VENDOR"
    reviewer: str = "ap.reviewer"


@router.post("/invoices/{run_id}/policy", status_code=201)
async def save_policy(run_id: int, body: PolicyIn, session: AsyncSession = Depends(get_session)):
    """Teach a rule without deciding the invoice, so it can be re-run under the new policy."""
    run = await _get_run(session, run_id)
    if run.status != RunStatus.NEEDS_REVIEW or run.superseded_by is not None:
        raise HTTPException(409, "Rules can be taught from an invoice that is waiting for review")
    text = body.policy_rule.strip()
    parsed_rule = await _parse_rule(session, run, text, body.policy_scope)
    if not set(parsed_rule[1]) - {"summary"}:
        raise HTTPException(422, "No limit or waiver could be read from that note. State an amount or percentage, "
                                 "for example: accept freight up to ₹6,000")
    rule_out = await _store_rule(session, run, text, body.reviewer, parsed_rule)
    session.add(RunStageEvent(run_id=run.id, stage_index=7, stage_name="POLICY_SAVED", status=StageStatus.PASSED,
                              detail_json={"reviewer": body.reviewer, "policy_rule": rule_out}, duration_ms=0))
    await session.commit()
    return ok({"policy_rule": rule_out}, 201)


@router.post("/invoices/{run_id}/rerun", status_code=202)
async def rerun_invoice(run_id: int, session: AsyncSession = Depends(get_session)):
    """Send the stored PDF of a run awaiting review through the whole pipeline again (e.g. after a new rule)."""
    old = await _get_run(session, run_id)
    if old.superseded_by is not None:
        raise HTTPException(409, f"Run {run_id} was already re-run as #{old.superseded_by}")
    if old.status != RunStatus.NEEDS_REVIEW:
        raise HTTPException(409, f"Only invoices waiting for review can be re-run (run {run_id} is {old.status.value})")
    path = settings.storage_dir / f"{old.file_hash}.pdf"
    if not path.exists():
        raise HTTPException(409, "The original PDF is no longer stored; please upload it again")
    data = path.read_bytes()
    new = InvoiceRun(filename=old.filename, file_hash=old.file_hash, status=RunStatus.PROCESSING,
                     intake={**(old.intake or {"channel": "upload"}), "rerun_of": old.id})
    session.add(new)
    await session.flush()
    claimed = await session.execute(
        update(InvoiceRun)
        .where(InvoiceRun.id == old.id, InvoiceRun.superseded_by.is_(None), InvoiceRun.status == RunStatus.NEEDS_REVIEW)
        .values(superseded_by=new.id).execution_options(synchronize_session=False))
    if claimed.rowcount != 1:
        await session.rollback()
        raise HTTPException(409, f"Run {run_id} was just changed by someone else")
    await session.commit()
    events.reset_channel(new.id)
    start_pipeline(new.id, data, new.filename)
    return ok({"run_id": new.id, "run_ids": [new.id], "rerun_of": old.id, "status": new.status.value,
               "stream_url": f"/api/invoices/{new.id}/stream"}, 202)


@router.post("/invoices/{run_id}/resolve")
async def resolve_invoice(run_id: int, body: ResolveIn, session: AsyncSession = Depends(get_session)):
    run = await _get_run(session, run_id)
    overridable = run.status == RunStatus.NEEDS_REVIEW or (run.status == RunStatus.REJECTED and run.auto_decided)
    if not overridable:
        raise HTTPException(409, f"Run {run_id} is {run.status.value}; only NEEDS_REVIEW or auto-REJECTED runs "
                                 "can be resolved")
    if run.superseded_by is not None:
        raise HTTPException(409, f"Run {run_id} was re-run as #{run.superseded_by}; review that run instead")
    overriding_block = run.status == RunStatus.REJECTED

    # Parse the rule before writing anything: the LLM call must not run inside a database write transaction.
    parsed_rule = None
    if body.policy_rule and body.policy_rule.strip():
        parsed_rule = await _parse_rule(session, run, body.policy_rule.strip(), body.policy_scope)

    # Claim the run with a compare-and-swap, so a double click or two reviewers can never draw a PO down twice.
    claimed = await session.execute(
        update(InvoiceRun)
        .where(InvoiceRun.id == run.id, InvoiceRun.status == run.status, InvoiceRun.superseded_by.is_(None),
               InvoiceRun.auto_decided.is_(run.auto_decided))
        .values(status=RunStatus.APPROVED if body.action == "APPROVE" else RunStatus.REJECTED,
                auto_decided=False, resolved_by=body.reviewer, resolved_at=datetime.now(timezone.utc),
                resolution_note=body.note)
        .execution_options(synchronize_session=False))
    if claimed.rowcount != 1:
        await session.rollback()
        raise HTTPException(409, f"Run {run_id} was just resolved by someone else")

    detail: dict[str, Any] = {"action": body.action, "reviewer": body.reviewer, "note": body.note,
                              "overrode_auto_rejection": overriding_block and body.action == "APPROVE"}
    po_amount = parse_money((run.math_audit or {}).get("po_amount")) or run.grand_total  # net of tax
    if body.action == "APPROVE" and run.matched_po_number and po_amount is not None:
        policy = await load_policy(session, run.vendor_id)
        try:
            detail["po_drawdown"] = await apply_po_drawdown(
                session, run.matched_po_number, po_amount, pct=policy["tolerance_pct"],
                abs_cap=policy["tolerance_abs"], enforce_ceiling=False)  # human override
        except DrawdownConflict as exc:
            raise HTTPException(409, str(exc)) from exc
    elif body.action == "APPROVE":
        detail["po_drawdown"] = None
        detail["warning"] = "Approved without a matched PO; no PO balance was updated"

    rule_out = None
    if parsed_rule is not None:
        rule_out = await _store_rule(session, run, body.policy_rule.strip(), body.reviewer, parsed_rule)
        detail["policy_rule"] = rule_out

    session.add(RunStageEvent(run_id=run.id, stage_index=7, stage_name="HUMAN_REVIEW",
                              status=StageStatus.PASSED, detail_json=detail, duration_ms=0))
    await session.commit()
    return ok({"run": _run_detail(await _get_run(session, run_id)), "policy_rule": rule_out})


# ----------------------------------------------------------------- policies

def _policy_out(p: PolicyFeedbackRule) -> dict[str, Any]:
    return {"id": p.id, "vendor_id": p.vendor_id, "rule_text": p.rule_text,
            "structured_override": p.structured_override, "created_by": p.created_by,
            "active": p.active, "created_at": p.created_at}


@router.get("/policies")
async def list_policies(include_inactive: bool = False, session: AsyncSession = Depends(get_session)):
    stmt = select(PolicyFeedbackRule).order_by(PolicyFeedbackRule.id.desc())
    if not include_inactive:
        stmt = stmt.where(PolicyFeedbackRule.active.is_(True))
    return ok([_policy_out(p) for p in (await session.execute(stmt)).scalars()])


@router.delete("/policies/{policy_id}")
async def delete_policy(policy_id: int, session: AsyncSession = Depends(get_session)):
    p = await session.get(PolicyFeedbackRule, policy_id)
    if p is None:
        raise HTTPException(404, f"Policy {policy_id} not found")
    p.active = False  # soft delete keeps the audit trail
    await session.commit()
    return ok({"id": policy_id, "active": False})


# ----------------------------------------------------------------- ERP export

ERP_COLUMNS = ["vendor_id", "vendor_name", "invoice_number", "po_number", "currency", "approved_amount",
               "approved_at", "run_id"]


def _csv_text(value: Any) -> str:
    """Text read from an invoice must never execute as a spreadsheet formula."""
    text = "" if value is None else str(value)
    return f"'{text}" if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def _approved_at(run: InvoiceRun) -> str:
    when = run.resolved_at or next((e.created_at for e in run.stage_events if e.stage_name == "DECISION"), None) \
        or run.uploaded_at
    if when.tzinfo is None:  # SQLite drops the zone; everything is stored in UTC
        when = when.replace(tzinfo=timezone.utc)
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@router.get("/exports/erp.csv")
async def export_erp(session: AsyncSession = Depends(get_session)):
    """Payment batch for NetSuite / SAP import: one row per approved invoice."""
    runs = (await session.execute(
        select(InvoiceRun).options(selectinload(InvoiceRun.stage_events))
        .where(InvoiceRun.status == RunStatus.APPROVED, InvoiceRun.superseded_by.is_(None))
        .order_by(InvoiceRun.id))).scalars().all()
    vendors = {v.id: v.legal_name for v in (await session.execute(select(Vendor))).scalars()}
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(ERP_COLUMNS)
    for r in runs:
        data = r.extracted_data or {}
        writer.writerow([
            r.vendor_id or "", _csv_text(vendors.get(r.vendor_id) or data.get("vendor_name")),
            _csv_text(r.invoice_number), _csv_text(r.matched_po_number),
            _csv_text(data.get("currency") or "INR"),
            "" if r.grand_total is None else str(r.grand_total), _approved_at(r), r.id,
        ])
    name = f"ap_sentinel_erp_batch_{datetime.now(timezone.utc):%Y%m%d}.csv"
    return Response(out.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ----------------------------------------------------------------- metrics

FRAUD_CODES = {"NEAR_DUPLICATE", "BANK_MISMATCH"}
OVERBILL_CODES = {"PRICE_VARIANCE", "FREIGHT_VARIANCE", "PO_OVERDRAWN", "TOTAL_MISMATCH", "SUBTOTAL_MISMATCH", "LINE_MATH",
                  "QTY_OVERBILLED"}


def _protected_amount(r: InvoiceRun) -> Decimal:
    """Money the process kept from going out the door, per run (current status)."""
    total = r.grand_total or Decimal("0.00")
    if r.status == RunStatus.REJECTED:
        return total
    if r.status != RunStatus.NEEDS_REVIEW:
        return Decimal("0.00")
    viols = [v for v in (r.rule_violations or []) if v.get("severity") != "INFO"]
    if any(v["code"] in FRAUD_CODES for v in viols):
        return total
    over = [Decimal(v["delta"]) for v in viols if v["code"] in OVERBILL_CODES and v.get("delta")]
    over = [d for d in over if d > 0]  # only amounts the vendor over-billed
    return min(max(over), total) if over else Decimal("0.00")


@router.get("/metrics")
async def metrics(session: AsyncSession = Depends(get_session)):
    runs = list((await session.execute(
        select(InvoiceRun).where(InvoiceRun.status != RunStatus.PROCESSING,
                                 InvoiceRun.superseded_by.is_(None)))).scalars())
    processing = (await session.execute(
        select(func.count()).select_from(InvoiceRun).where(InvoiceRun.status == RunStatus.PROCESSING))).scalar_one()
    n = len(runs)
    by_status = {s.value: sum(1 for r in runs if r.status == s) for s in RunStatus if s != RunStatus.PROCESSING}
    auto_approved = sum(1 for r in runs if r.status == RunStatus.APPROVED and r.auto_decided)
    human_touched = sum(1 for r in runs if r.auto_decided is False or r.status == RunStatus.NEEDS_REVIEW)
    latencies = [r.processing_time_ms for r in runs if r.processing_time_ms is not None]
    costs = [r.total_cost_inr for r in runs if r.total_cost_inr is not None]
    protected = sum((_protected_amount(r) for r in runs), Decimal("0.00"))
    minutes_saved = n * settings.manual_minutes_per_invoice - human_touched * settings.review_minutes_per_invoice
    total_cost = sum(costs, Decimal("0")).quantize(COST_QUANT)
    return ok({
        "total_runs": n,
        "in_progress": processing,
        "by_status": by_status,
        "amount_protected": to_money(protected),
        "auto_approval_rate_pct": to_money(Decimal(auto_approved) * 100 / n) if n else Decimal("0.00"),
        "avg_latency_ms": int(sum(latencies) / len(latencies)) if latencies else None,
        "estimated_hours_saved": to_money(Decimal(max(minutes_saved, 0)) / 60),
        "billing_tier": settings.billing_tier,
        "actual_llm_spend_inr": Decimal("0.00") if settings.billing_tier == "Free Tier" else total_cost,
        "estimated_paid_equivalent_inr": total_cost,
        "avg_paid_equivalent_per_invoice_inr": (total_cost / len(costs)).quantize(COST_QUANT) if costs else None,
        "assumptions": {
            "manual_minutes_per_invoice": settings.manual_minutes_per_invoice,
            "review_minutes_per_invoice": settings.review_minutes_per_invoice,
            "paid_equivalent_pricing": "₹26.40 per 1M input tokens, ₹220.00 per 1M output tokens (assumes ₹88 per US dollar of list price)",
            "amount_protected": ("full total of REJECTED runs and of NEEDS_REVIEW runs held for fraud signals; "
                                  "overbilled amount for runs held on price/freight/PO-balance variance"),
        },
    })
