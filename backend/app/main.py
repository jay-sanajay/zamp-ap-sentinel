"""FastAPI entrypoint for Zamp AP Sentinel."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from . import __version__
from .config import get_settings
from .database import SessionLocal, get_session, init_db
from .models import POStatus, PurchaseOrder, Vendor, VendorStatus
from .schemas import HealthOut, PurchaseOrderOut, ResetOut, VendorOut
from .seed import counts, reset_demo, seed
from .api_invoices import router as invoices_router
from .api_ledger import router as ledger_router
from .engine.pipeline import recover_interrupted_runs

settings = get_settings()
log = logging.getLogger("ap_sentinel")


@asynccontextmanager
async def lifespan(_: FastAPI):
    await init_db()
    if settings.seed_on_startup:
        async with SessionLocal() as session:
            await seed(session)  # idempotent: no-op when data already present
    recovered = await recover_interrupted_runs()
    if recovered:
        log.warning("marked %d interrupted run(s) as NEEDS_REVIEW", recovered)
    yield


app = FastAPI(title=settings.app_name, version=__version__, lifespan=lifespan)


class JSONErrorMiddleware:
    """Unhandled exceptions become `{"detail": "..."}` JSON 500s, never tracebacks.

    Registered *before* CORSMiddleware so CORS wraps it: the browser can read the error body
    instead of reporting a misleading CORS failure.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = False

        async def tracking_send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, tracking_send)
        except Exception as exc:
            log.exception("unhandled error on %s %s", scope.get("method"), scope.get("path"))
            if started:  # headers already sent (e.g. mid-stream); nothing more we can do
                return
            resp = JSONResponse(status_code=500, content={
                "detail": f"Internal error ({exc.__class__.__name__}). The team has the log; please retry."})
            await resp(scope, receive, send)


app.add_middleware(JSONErrorMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_origin_regex=settings.cors_regex,
    allow_credentials=False,  # the UI never sends cookies; keeps "*" valid
    allow_methods=["*"],
    allow_headers=["*"],
)


app.include_router(invoices_router)
app.include_router(ledger_router)


@app.exception_handler(RequestValidationError)
async def invalid_request(_: Request, exc: RequestValidationError) -> JSONResponse:
    """One readable sentence per problem, in the same `{"detail": "..."}` shape as every other error."""
    problems = []
    for err in exc.errors():
        where = " ".join(str(p + 1 if isinstance(p, int) else p) for p in err["loc"] if p != "body")
        message = err["msg"].removeprefix("Value error, ")
        problems.append(f"{where.replace('_', ' ')}: {message}" if where else message)
    return JSONResponse(status_code=422, content={"detail": "; ".join(problems)[:600]})


@app.get("/api/health", response_model=HealthOut)
async def health(session: AsyncSession = Depends(get_session)) -> HealthOut:
    try:
        await session.execute(text("SELECT 1"))
        db_state = "ok"
        table_counts = await counts(session)
    except Exception as exc:  # pragma: no cover - surfaced to the caller
        db_state = f"error: {exc.__class__.__name__}"
        table_counts = {}
    return HealthOut(
        status="ok" if db_state == "ok" else "degraded",
        service=settings.app_name,
        version=__version__,
        environment=settings.environment,
        database=db_state,
        counts=table_counts,
        models={"extraction": settings.extraction_model, "triage": settings.triage_model},
        gemini_key_configured=bool(settings.gemini_api_key),
        llm_engine="gemini" if settings.use_live_llm else "offline",
        llm_provider="Google Gemini (google-genai)",
        billing_tier=settings.billing_tier,
        cost_basis="estimated paid-equivalent at ₹26.40/MTok in, ₹220.00/MTok out; actual spend ₹0 on Free Tier",
        server_time=datetime.now(timezone.utc).isoformat(),
    )


@app.get("/api/ping")
async def ping() -> dict[str, str]:
    """Cheap liveness probe (no DB): used by the UI to detect Render cold starts."""
    return {"status": "ok"}


@app.get("/api/vendors", response_model=list[VendorOut])
async def list_vendors(
    status: VendorStatus | None = Query(None),
    session: AsyncSession = Depends(get_session),
) -> list[Vendor]:
    stmt = select(Vendor).order_by(Vendor.id)
    if status is not None:
        stmt = stmt.where(Vendor.status == status)
    return list((await session.execute(stmt)).scalars())


def _po_query():
    return select(PurchaseOrder).options(selectinload(PurchaseOrder.vendor)).order_by(PurchaseOrder.po_number)


@app.get("/api/pos", response_model=list[PurchaseOrderOut])
async def list_pos(
    status: POStatus | None = Query(None),
    vendor_id: int | None = Query(None),
    session: AsyncSession = Depends(get_session),
) -> list[PurchaseOrder]:
    stmt = _po_query()
    if status is not None:
        stmt = stmt.where(PurchaseOrder.status == status)
    if vendor_id is not None:
        stmt = stmt.where(PurchaseOrder.vendor_id == vendor_id)
    return list((await session.execute(stmt)).scalars())


@app.get("/api/pos/{po_number}", response_model=PurchaseOrderOut)
async def get_po(po_number: str, session: AsyncSession = Depends(get_session)) -> PurchaseOrder:
    po = (await session.execute(_po_query().where(PurchaseOrder.po_number == po_number))).scalar_one_or_none()
    if po is None:
        raise HTTPException(status_code=404, detail=f"PO {po_number} not found")
    return po


@app.post("/api/reset-demo", response_model=ResetOut)
async def reset(session: AsyncSession = Depends(get_session)) -> ResetOut:
    from .engine import events
    from .engine.pipeline import cancel_active_runs

    await cancel_active_runs()  # an in-flight run must not write into the freshly reset database
    events.clear_all()
    return ResetOut(status="reset", counts=await reset_demo(session))
