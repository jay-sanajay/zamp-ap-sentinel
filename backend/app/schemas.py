"""Pydantic v2 response models. Decimal fields serialise to exact JSON strings."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from .models import POStatus, VendorStatus


class POLineItem(BaseModel):
    sku: str
    description: str
    qty: Decimal
    unit_price: Decimal
    total: Decimal


class VendorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    legal_name: str
    aliases: list[str]
    tax_id: str
    bank_last4: str
    status: VendorStatus
    payment_terms_days: int
    default_tolerance_pct: Decimal
    default_tolerance_abs: Decimal


class VendorRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    legal_name: str
    status: VendorStatus


class PurchaseOrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    po_number: str
    vendor_id: int
    vendor: VendorRef
    currency: str
    total_amount: Decimal
    invoiced_amount_to_date: Decimal
    remaining_amount: Decimal
    status: POStatus
    line_items: list[POLineItem]
    issue_date: date
    expiry_date: date


class HealthOut(BaseModel):
    status: str
    service: str
    version: str
    environment: str
    database: str
    counts: dict[str, int]
    models: dict[str, str]
    gemini_key_configured: bool
    llm_engine: str
    llm_provider: str
    billing_tier: str
    cost_basis: str
    server_time: str


class ResetOut(BaseModel):
    status: str
    counts: dict[str, int] = Field(default_factory=dict)
