"""Pydantic response schemas for Gemini structured output (response_mime_type=application/json).

Money is always requested as a *string* exactly as printed so no float ever enters the
system; Python parses it into Decimal in the validator.
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

FIELD_NAMES = [
    "vendor_name",
    "vendor_tax_id",
    "bank_last4",
    "invoice_number",
    "invoice_date",
    "due_date",
    "po_number",
    "currency",
    "line_items",
    "subtotal",
    "tax_amount",
    "shipping_freight",
    "grand_total",
]

WAIVABLE_RULES = [
    "PRICE_VARIANCE",
    "FREIGHT_VARIANCE",
    "PO_EXPIRED",
    "LOW_CONFIDENCE",
    "BANK_MISMATCH",
    "UNMATCHED_LINE",
    "CURRENCY_MISMATCH",
]
WaivableRule = Literal[
    "PRICE_VARIANCE", "FREIGHT_VARIANCE", "PO_EXPIRED", "LOW_CONFIDENCE",
    "BANK_MISMATCH", "UNMATCHED_LINE", "CURRENCY_MISMATCH",
]


class ExtractedLine(BaseModel):
    sku: Optional[str] = None
    description: str
    qty: Optional[str] = Field(None, description="quantity exactly as printed")
    unit_price: Optional[str] = Field(None, description="digits and decimal point only")
    total: Optional[str] = Field(None, description="line amount, digits and decimal point only")


class FieldConfidence(BaseModel):
    vendor_name: float
    vendor_tax_id: float
    bank_last4: float
    invoice_number: float
    invoice_date: float
    due_date: float
    po_number: float
    currency: float
    line_items: float
    subtotal: float
    tax_amount: float
    shipping_freight: float
    grand_total: float


class InvoiceExtraction(BaseModel):
    vendor_name: Optional[str] = None
    vendor_tax_id: Optional[str] = None
    bank_last4: Optional[str] = Field(None, description="last 4 digits of the remit-to bank account")
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = Field(None, description="YYYY-MM-DD")
    due_date: Optional[str] = Field(None, description="YYYY-MM-DD")
    po_number: Optional[str] = Field(None, description="purchase order reference if printed, else null")
    currency: Optional[str] = Field(None, description="ISO-4217 code")
    line_items: list[ExtractedLine] = Field(default_factory=list)
    subtotal: Optional[str] = None
    tax_amount: Optional[str] = None
    tax_inclusive: Optional[bool] = Field(
        None, description="true if the printed prices/subtotal already INCLUDE the tax shown (e.g. 'prices include "
                          "GST'); false if tax is added on top of the subtotal; null if no tax is shown")
    shipping_freight: Optional[str] = None
    grand_total: Optional[str] = None
    field_confidence: FieldConfidence
    extraction_notes: str = ""


class POMatch(BaseModel):
    po_number: Optional[str] = None
    confidence: float
    reasoning: str


class Narrative(BaseModel):
    manager_summary: str
    vendor_email: Optional[str] = None


class PolicyOverride(BaseModel):
    tolerance_pct: Optional[str] = None
    tolerance_abs: Optional[str] = None
    max_freight_abs: Optional[str] = None
    auto_approve_limit: Optional[str] = None
    waive_rules: list[WaivableRule] = Field(default_factory=list)
    summary: str
