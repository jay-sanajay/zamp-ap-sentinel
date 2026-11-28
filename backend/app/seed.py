"""Idempotent demo seed.

Every record is keyed on a natural key (vendor tax_id, po_number, invoice file_hash), so
calling seed() repeatedly never duplicates data. reset_demo() wipes all tables first.

Scenario map (what each record exists to exercise):
  PO-2026-1001  Apex Industrial      OPEN               happy path, exact 3-way match
  PO-2026-1002  BlueRiver Logistics  PARTIALLY_INVOICED 50% billed by INV-8841 -> split-PO test
  PO-2026-1003  Cobalt Cloud         OPEN               invoice omits PO#, must be inferred
  PO-2026-1004  Northfield Interiors CLOSED (expired)   invoice against closed PO -> reject
  PO-2026-1005  Cobalt Cloud         OPEN               decoy so implicit matching is non-trivial
  PO-2026-1006  Meridian Trade       OPEN               valid PO but vendor SUSPENDED -> block
  INV-8841      BlueRiver Logistics  APPROVED run       near-duplicate / resubmission detection
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .database import SessionLocal, init_db
from .models import (
    ExtractionMode,
    InvoiceRun,
    POStatus,
    PolicyFeedbackRule,
    PurchaseOrder,
    RunStageEvent,
    RunStatus,
    StageStatus,
    Vendor,
    VendorStatus,
)
from .money import to_money

D = Decimal

VENDORS: list[dict] = [
    {
        "legal_name": "Apex Industrial Supplies Inc.",
        "aliases": ["Apex Industrial", "Apex Supplies", "APEX IND. SUPPLIES", "Apex Industrial Supplies"],
        "tax_id": "84-3920117",
        "bank_last4": "4417",
        "status": VendorStatus.APPROVED,
        "payment_terms_days": 30,
    },
    {
        "legal_name": "BlueRiver Logistics LLC",
        "aliases": ["BlueRiver Logistics", "Blue River Logistics", "BRL Freight", "BlueRiver"],
        "tax_id": "47-1856302",
        "bank_last4": "9082",
        "status": VendorStatus.APPROVED,
        "payment_terms_days": 45,
        "default_tolerance_pct": D("1.00"),
        "default_tolerance_abs": D("50.00"),
    },
    {
        "legal_name": "Cobalt Cloud Services Inc.",
        "aliases": ["Cobalt Cloud", "CobaltCloud", "Cobalt Cloud Svcs", "CCS"],
        "tax_id": "93-2271548",
        "bank_last4": "3356",
        "status": VendorStatus.APPROVED,
        "payment_terms_days": 30,
    },
    {
        "legal_name": "Northfield Office Interiors Co.",
        "aliases": ["Northfield Interiors", "Northfield Office", "NOI Co."],
        "tax_id": "26-7714093",
        "bank_last4": "6620",
        "status": VendorStatus.APPROVED,
        "payment_terms_days": 60,
        "default_tolerance_pct": D("3.00"),
        "default_tolerance_abs": D("250.00"),
    },
    {
        "legal_name": "Meridian Trade Partners Ltd.",
        "aliases": ["Meridian Trade", "Meridian Trading", "MTP Ltd"],
        "tax_id": "61-4408825",
        "bank_last4": "0193",
        "status": VendorStatus.SUSPENDED,  # bank-detail change under compliance review
        "payment_terms_days": 30,
    },
]


def _line(sku: str, description: str, qty: int | str, unit_price: str) -> dict:
    q = D(str(qty))
    up = to_money(unit_price)
    return {
        "sku": sku,
        "description": description,
        "qty": str(q),
        "unit_price": str(up),
        "total": str(to_money(q * up)),
    }


def _po_total(lines: list[dict]) -> Decimal:
    return sum((D(li["total"]) for li in lines), D("0.00"))


PURCHASE_ORDERS: list[dict] = [
    {
        "po_number": "PO-2026-1001",
        "vendor_tax_id": "84-3920117",
        "currency": "USD",
        "status": POStatus.OPEN,
        "invoiced_amount_to_date": D("0.00"),
        "line_items": [
            _line("SAF-HLM-01", "ANSI Type II safety helmet", 200, "18.50"),
            _line("SAF-VST-02", "Class 2 hi-vis vest", 200, "12.25"),
            _line("SAF-BT-07", "Steel-toe work boot", 50, "89.00"),
        ],
        "issue_date": date(2026, 10, 1),
        "expiry_date": date(2027, 3, 31),
    },
    {
        "po_number": "PO-2026-1002",
        "vendor_tax_id": "47-1856302",
        "currency": "USD",
        "status": POStatus.PARTIALLY_INVOICED,
        "invoiced_amount_to_date": D("12000.00"),  # INV-8841, see HISTORICAL_RUNS
        "line_items": [
            _line("FRT-LTL-Q4", "LTL freight, Chicago-Dallas lane (monthly)", 3, "6000.00"),
            _line("FRT-WHS-Q4", "Cross-dock warehousing (monthly)", 3, "2000.00"),
        ],
        "issue_date": date(2026, 9, 15),
        "expiry_date": date(2027, 1, 31),
    },
    {
        "po_number": "PO-2026-1003",
        "vendor_tax_id": "93-2271548",
        "currency": "USD",
        "status": POStatus.OPEN,
        "invoiced_amount_to_date": D("0.00"),
        "line_items": [
            _line("CLD-RI-12M", "Reserved compute, 12-month commitment", 1, "8400.00"),
            _line("CLD-BKP-TB", "Managed backup storage (TB-month)", 20, "45.00"),
            _line("CLD-SUP-PRM", "Premium support, annual", 1, "1200.00"),
        ],
        "issue_date": date(2026, 10, 20),
        "expiry_date": date(2027, 10, 19),
    },
    {
        "po_number": "PO-2026-1004",
        "vendor_tax_id": "26-7714093",
        "currency": "USD",
        "status": POStatus.CLOSED,
        "invoiced_amount_to_date": None,  # fully invoiced -> set to total below
        "line_items": [
            _line("FUR-DSK-SS", "Sit-stand desk, 60in", 25, "480.00"),
            _line("FUR-CHR-ERG", "Ergonomic task chair", 25, "150.00"),
        ],
        "issue_date": date(2026, 1, 10),
        "expiry_date": date(2026, 6, 30),
    },
    {
        "po_number": "PO-2026-1005",
        "vendor_tax_id": "93-2271548",
        "currency": "USD",
        "status": POStatus.OPEN,
        "invoiced_amount_to_date": D("0.00"),
        "line_items": [
            _line("SAAS-OBS-SEAT", "Observability platform seat, annual", 50, "36.00"),
            _line("SAAS-ONB", "Onboarding & migration services", 1, "2500.00"),
        ],
        "issue_date": date(2026, 11, 2),
        "expiry_date": date(2027, 11, 1),
    },
    {
        "po_number": "PO-2026-1006",
        "vendor_tax_id": "61-4408825",
        "currency": "USD",
        "status": POStatus.OPEN,
        "invoiced_amount_to_date": D("0.00"),
        "line_items": [
            _line("PKG-CRT-L", "Corrugated shipping cartons, large (bundle of 100)", 45, "155.00"),
            _line("PKG-PLT-W", "Heat-treated wooden pallets", 60, "48.25"),
        ],
        "issue_date": date(2026, 8, 5),
        "expiry_date": date(2027, 2, 5),
    },
    {
        # Itemised PO that the vendor bills as one bundled line with sales tax on top (sample 11).
        "po_number": "PO-2026-1007",
        "vendor_tax_id": "26-7714093",
        "currency": "USD",
        "status": POStatus.OPEN,
        "invoiced_amount_to_date": D("0.00"),
        "line_items": [
            _line("FUR-CHR-ERG", "Ergonomic task chair", 16, "350.00"),
            _line("FUR-ARM-MON", "Dual monitor arm", 8, "75.00"),
            _line("SVC-ASM", "Delivery and on-site assembly", 1, "400.00"),
        ],
        "issue_date": date(2026, 11, 3),
        "expiry_date": date(2027, 5, 31),
    },
    {
        # PO priced net of VAT; the vendor invoices with VAT embedded in its prices (sample 12).
        "po_number": "PO-2026-1008",
        "vendor_tax_id": "84-3920117",
        "currency": "USD",
        "status": POStatus.OPEN,
        "invoiced_amount_to_date": D("0.00"),
        "line_items": [
            _line("SAF-JKT-04", "Insulated hi-vis winter jacket", 40, "90.00"),
        ],
        "issue_date": date(2026, 11, 5),
        "expiry_date": date(2027, 4, 30),
    },
]


def _historical_inv_8841() -> dict:
    lines = [
        {"description": "LTL freight, Chicago-Dallas lane - Oct/Nov", "qty": "1.5", "unit_price": "6000.00", "total": "9000.00", "sku": "FRT-LTL-Q4"},
        {"description": "Cross-dock warehousing - Oct/Nov", "qty": "1.5", "unit_price": "2000.00", "total": "3000.00", "sku": "FRT-WHS-Q4"},
    ]
    subtotal = sum((D(li["total"]) for li in lines), D("0.00"))
    tax = D("0.00")
    total = subtotal + tax
    file_hash = hashlib.sha256(b"seed::BlueRiver::INV-8841::2026-11-04").hexdigest()
    return {
        "filename": "BlueRiver_INV-8841.pdf",
        "file_hash": file_hash,
        "uploaded_at": datetime(2026, 11, 4, 14, 32, tzinfo=timezone.utc),
        "status": RunStatus.APPROVED,
        "decision_summary": (
            "Approved: BlueRiver Logistics LLC invoice INV-8841 for USD 12,000.00 matches PO-2026-1002 "
            "(first 50% of contracted freight and warehousing). Line math verified, vendor approved, "
            "within PO remaining balance."
        ),
        "confidence_score": D("97.50"),
        "extraction_mode": ExtractionMode.TEXT_NATIVE,
        "extracted_data": {
            "vendor_name": "BlueRiver Logistics LLC",
            "vendor_tax_id": "47-1856302",
            "invoice_number": "INV-8841",
            "invoice_date": "2026-11-03",
            "due_date": "2026-12-18",
            "po_number": "PO-2026-1002",
            "currency": "USD",
            "bank_last4": "9082",
            "line_items": lines,
            "subtotal": str(subtotal),
            "tax_amount": str(tax),
            "shipping_freight": "0.00",
            "grand_total": str(total),
        },
        "matched_po_number": "PO-2026-1002",
        "invoice_number": "INV-8841",
        "grand_total": total,
        "auto_decided": True,
        "math_audit": {
            "line_sum": str(subtotal),
            "stated_subtotal": str(subtotal),
            "subtotal_delta": "0.00",
            "computed_total": str(total),
            "stated_total": str(total),
            "total_delta": "0.00",
            "po_remaining_before": "24000.00",
            "po_remaining_after": "12000.00",
            "passed": True,
        },
        "rule_violations": [],
        "drafted_action_email": None,
        "processing_time_ms": 8420,
        "total_cost_usd": D("0.004210"),  # paid-equivalent estimate; Free Tier actual $0
        "stages": [
            ("INGEST", StageStatus.PASSED, {"pages": 1, "bytes": 48213, "extraction_mode": "TEXT_NATIVE"}, 120),
            ("EXTRACT", StageStatus.PASSED, {"engine": "gemini", "model": "gemini-3.5-flash-lite", "fields_found": 12}, 5210),
            ("MATH_AUDIT", StageStatus.PASSED, {"line_sum": "12000.00", "total_delta": "0.00", "passed": True}, 15),
            ("VENDOR_DEDUP", StageStatus.PASSED, {"vendor": {"id": 2, "legal_name": "BlueRiver Logistics LLC", "status": "APPROVED"}, "duplicates": {"tier1": [], "tier2": []}}, 75),
            ("PO_MATCH", StageStatus.PASSED, {"po": {"po_number": "PO-2026-1002", "method": "EXPLICIT"}}, 60),
            ("DECISION", StageStatus.PASSED, {"decision": "APPROVED"}, 2940),
        ],
    }


async def _upsert_vendors(session: AsyncSession) -> dict[str, Vendor]:
    by_tax: dict[str, Vendor] = {}
    for spec in VENDORS:
        v = (await session.execute(select(Vendor).where(Vendor.tax_id == spec["tax_id"]))).scalar_one_or_none()
        if v is None:
            v = Vendor(**spec)
            session.add(v)
        by_tax[spec["tax_id"]] = v
    await session.flush()
    return by_tax


async def _upsert_pos(session: AsyncSession, vendors: dict[str, Vendor]) -> None:
    for spec in PURCHASE_ORDERS:
        exists = (
            await session.execute(select(PurchaseOrder.id).where(PurchaseOrder.po_number == spec["po_number"]))
        ).scalar_one_or_none()
        if exists is not None:
            continue
        data = dict(spec)
        vendor = vendors[data.pop("vendor_tax_id")]
        total = _po_total(data["line_items"])
        if data["invoiced_amount_to_date"] is None:
            data["invoiced_amount_to_date"] = total
        session.add(PurchaseOrder(vendor_id=vendor.id, total_amount=total, **data))
    await session.flush()


async def _upsert_history(session: AsyncSession) -> None:
    spec = _historical_inv_8841()
    exists = (
        await session.execute(select(InvoiceRun.id).where(InvoiceRun.file_hash == spec["file_hash"]))
    ).scalar_one_or_none()
    if exists is not None:
        return
    stages = spec.pop("stages")
    vendor = (await session.execute(select(Vendor).where(Vendor.tax_id == "47-1856302"))).scalar_one()
    run = InvoiceRun(vendor_id=vendor.id, **spec)
    for i, (name, status, detail, ms) in enumerate(stages, start=1):
        run.stage_events.append(
            RunStageEvent(
                stage_index=i,
                stage_name=name,
                status=status,
                detail_json=detail,
                duration_ms=ms,
                created_at=spec["uploaded_at"],
            )
        )
    session.add(run)
    await session.flush()


async def seed(session: AsyncSession) -> dict[str, int]:
    vendors = await _upsert_vendors(session)
    await _upsert_pos(session, vendors)
    await _upsert_history(session)
    await session.commit()
    return await counts(session)


async def counts(session: AsyncSession) -> dict[str, int]:
    async def n(model) -> int:
        return (await session.execute(select(func.count()).select_from(model))).scalar_one()

    return {
        "vendors": await n(Vendor),
        "purchase_orders": await n(PurchaseOrder),
        "invoice_runs": await n(InvoiceRun),
        "run_stage_events": await n(RunStageEvent),
        "policy_feedback_rules": await n(PolicyFeedbackRule),
    }


async def reset_demo(session: AsyncSession) -> dict[str, int]:
    """Wipe every table (children first) and re-seed the canonical demo state."""
    for model in (RunStageEvent, InvoiceRun, PolicyFeedbackRule, PurchaseOrder, Vendor):
        await session.execute(delete(model))
    await session.commit()
    return await seed(session)


async def _main(reset: bool) -> None:
    await init_db()
    async with SessionLocal() as session:
        result = await (reset_demo(session) if reset else seed(session))
    print(result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Seed the AP Sentinel demo database")
    parser.add_argument("--reset", action="store_true", help="wipe all tables before seeding")
    asyncio.run(_main(parser.parse_args().reset))
