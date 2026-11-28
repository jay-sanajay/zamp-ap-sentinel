"""Live master data: add vendors and purchase orders, and render a matching test invoice for any PO."""

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from .database import get_session
from .engine.dedup import normalize_name
from .invoice_pdf import InvoiceSpec, render_pdf
from .models import POStatus, PurchaseOrder, Vendor, VendorStatus
from .money import to_money
from .schemas import PurchaseOrderOut, VendorOut

router = APIRouter(prefix="/api")

MAX_AMOUNT = Decimal("999999999.99")  # fits Money(12, 2) with headroom for drawdown tolerance


def _clean(value: str) -> str:
    return " ".join(value.split())


class VendorIn(BaseModel):
    legal_name: str = Field(min_length=3, max_length=120)
    tax_id: str = Field(min_length=5, max_length=32, description="GSTIN or other tax ID")
    bank_last4: str
    status: VendorStatus = VendorStatus.APPROVED
    aliases: list[str] = Field(default_factory=list, max_length=10)
    payment_terms_days: int = Field(30, ge=0, le=365)
    default_tolerance_pct: Decimal = Field(Decimal("2.00"), ge=0, le=25, decimal_places=2)
    default_tolerance_abs: Decimal = Field(Decimal("8000.00"), ge=0, le=MAX_AMOUNT, decimal_places=2)

    @field_validator("legal_name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = _clean(v)
        if len(v) < 3 or not normalize_name(v):
            raise ValueError("enter the vendor's legal name")
        return v

    @field_validator("tax_id")
    @classmethod
    def _tax_id(cls, v: str) -> str:
        v = re.sub(r"\s+", "", v).upper()
        if not re.fullmatch(r"[A-Z0-9-]{5,32}", v):
            raise ValueError("use letters, digits and hyphens only (at least 5)")
        return v

    @field_validator("bank_last4")
    @classmethod
    def _bank(cls, v: str) -> str:
        v = v.strip()
        if not re.fullmatch(r"\d{4}", v):
            raise ValueError("must be exactly 4 digits")
        return v

    @field_validator("aliases")
    @classmethod
    def _aliases(cls, v: list[str]) -> list[str]:
        return [a for a in dict.fromkeys(_clean(x)[:120] for x in v) if a]


class POLineIn(BaseModel):
    sku: str | None = Field(None, max_length=32)
    description: str = Field(min_length=1, max_length=120)
    qty: Decimal = Field(gt=0, le=1_000_000, decimal_places=2)
    unit_price: Decimal = Field(gt=0, le=MAX_AMOUNT, decimal_places=2)


class PurchaseOrderIn(BaseModel):
    po_number: str = Field(min_length=3, max_length=32)
    vendor_id: int
    line_items: list[POLineIn] = Field(min_length=1, max_length=12)
    issue_date: date | None = None
    expiry_date: date | None = None

    @field_validator("po_number")
    @classmethod
    def _number(cls, v: str) -> str:
        v = re.sub(r"\s+", "", v).upper()
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9/-]{2,31}", v):
            raise ValueError("use letters, digits, hyphens or slashes, e.g. PO-2026-2001")
        return v

    @model_validator(mode="after")
    def _dates(self):
        self.issue_date = self.issue_date or date.today()
        self.expiry_date = self.expiry_date or self.issue_date + timedelta(days=365)
        if self.expiry_date < self.issue_date:
            raise ValueError("expiry date cannot be before the issue date")
        return self


@router.post("/vendors", response_model=VendorOut, status_code=201)
async def create_vendor(body: VendorIn, session: AsyncSession = Depends(get_session)) -> Vendor:
    wanted = {normalize_name(n) for n in [body.legal_name, *body.aliases]} - {""}
    for v in (await session.execute(select(Vendor))).scalars():
        if v.tax_id.upper() == body.tax_id:
            raise HTTPException(409, f"Tax ID {body.tax_id} already belongs to {v.legal_name}")
        # A second vendor answering to the same name would make invoice matching ambiguous.
        if wanted & {normalize_name(n) for n in [v.legal_name, *(v.aliases or [])]}:
            raise HTTPException(409, f"That name or alias already belongs to {v.legal_name}")
    vendor = Vendor(**body.model_dump())
    session.add(vendor)
    try:
        await session.commit()
    except IntegrityError as exc:
        raise HTTPException(409, "A vendor with that name or tax ID already exists") from exc
    return vendor


async def _po_with_vendor(session: AsyncSession, po_number: str) -> PurchaseOrder | None:
    return (await session.execute(
        select(PurchaseOrder).options(selectinload(PurchaseOrder.vendor))
        .where(PurchaseOrder.po_number == po_number))).scalar_one_or_none()


@router.post("/purchase-orders", response_model=PurchaseOrderOut, status_code=201)
async def create_purchase_order(body: PurchaseOrderIn, session: AsyncSession = Depends(get_session)) -> PurchaseOrder:
    vendor = await session.get(Vendor, body.vendor_id)
    if vendor is None:
        raise HTTPException(404, f"Vendor {body.vendor_id} not found")
    if await _po_with_vendor(session, body.po_number) is not None:
        raise HTTPException(409, f"{body.po_number} already exists")
    lines, total, skus = [], Decimal("0.00"), set()
    for i, li in enumerate(body.line_items, start=1):
        sku = re.sub(r"\s+", "-", (li.sku or "").strip()).upper() or f"ITEM-{i:02d}"
        if sku in skus:
            raise HTTPException(422, f"Line {i}: SKU {sku} is used twice on this PO")
        skus.add(sku)
        amount = to_money(li.qty * li.unit_price)
        total += amount
        lines.append({"sku": sku, "description": _clean(li.description), "qty": format(li.qty.normalize(), "f"),
                      "unit_price": str(to_money(li.unit_price)), "total": str(amount)})
    if total > MAX_AMOUNT:
        raise HTTPException(422, "PO total is too large for this demo")
    session.add(PurchaseOrder(
        po_number=body.po_number, vendor_id=vendor.id, currency="INR", total_amount=total,
        invoiced_amount_to_date=Decimal("0.00"), status=POStatus.OPEN, line_items=lines,
        issue_date=body.issue_date, expiry_date=body.expiry_date))
    try:
        await session.commit()
    except IntegrityError as exc:
        raise HTTPException(409, f"{body.po_number} already exists") from exc
    session.expire_all()
    return await _po_with_vendor(session, body.po_number)


@router.get("/purchase-orders/{po_number:path}/sample-invoice")
async def sample_invoice(po_number: str, session: AsyncSession = Depends(get_session)):
    """A vendor invoice PDF that bills this PO exactly, so a PO created live can be tested straight away."""
    po = await _po_with_vendor(session, po_number)
    if po is None:
        raise HTTPException(404, f"PO {po_number} not found")
    today = date.today()
    stem = re.sub(r"[^A-Z0-9]+", "-", po.po_number)
    spec = InvoiceSpec(
        vendor_name=po.vendor.legal_name, vendor_address="India", tax_id=po.vendor.tax_id,
        invoice_number=f"INV-{stem}", invoice_date=today.isoformat(),
        due_date=(today + timedelta(days=po.vendor.payment_terms_days)).isoformat(),
        po_number=po.po_number, bank_last4=po.vendor.bank_last4, currency=po.currency,
        lines=[(li["sku"], li["description"][:46], str(li["qty"]), str(li["unit_price"])) for li in po.line_items],
    )
    return Response(render_pdf(spec), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="invoice_{stem}.pdf"'})
