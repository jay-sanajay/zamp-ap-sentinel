"""ORM models. Every currency/percentage column is Money (Numeric(12, 2) -> Decimal)."""

from __future__ import annotations

import enum
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base
from .money import Money


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class VendorStatus(str, enum.Enum):
    APPROVED = "APPROVED"
    SUSPENDED = "SUSPENDED"


class POStatus(str, enum.Enum):
    OPEN = "OPEN"
    PARTIALLY_INVOICED = "PARTIALLY_INVOICED"
    CLOSED = "CLOSED"


class RunStatus(str, enum.Enum):
    PROCESSING = "PROCESSING"
    APPROVED = "APPROVED"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    REJECTED = "REJECTED"


class ExtractionMode(str, enum.Enum):
    TEXT_NATIVE = "TEXT_NATIVE"
    VISION_OCR = "VISION_OCR"


class StageStatus(str, enum.Enum):
    RUNNING = "RUNNING"
    PASSED = "PASSED"
    WARNING = "WARNING"
    FAILED = "FAILED"


def _enum(e: type[enum.Enum]) -> Enum:
    return Enum(e, native_enum=False, validate_strings=True, length=32)


class Vendor(Base):
    __tablename__ = "vendors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    legal_name: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    aliases: Mapped[list[str]] = mapped_column(JSON, default=list)
    tax_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    bank_last4: Mapped[str] = mapped_column(String(4))
    status: Mapped[VendorStatus] = mapped_column(_enum(VendorStatus), default=VendorStatus.APPROVED)
    payment_terms_days: Mapped[int] = mapped_column(Integer, default=30)
    default_tolerance_pct: Mapped[Decimal] = mapped_column(Money(5, 2), default=Decimal("2.00"))
    default_tolerance_abs: Mapped[Decimal] = mapped_column(Money(12, 2), default=Decimal("8000.00"))

    purchase_orders: Mapped[list[PurchaseOrder]] = relationship(back_populates="vendor")


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    po_number: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"), index=True)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    total_amount: Mapped[Decimal] = mapped_column(Money(12, 2))
    invoiced_amount_to_date: Mapped[Decimal] = mapped_column(Money(12, 2), default=Decimal("0.00"))
    status: Mapped[POStatus] = mapped_column(_enum(POStatus), default=POStatus.OPEN)
    # [{sku, description, qty, unit_price, total}] with money as exact strings
    line_items: Mapped[list[dict]] = mapped_column(JSON, default=list)
    issue_date: Mapped[date] = mapped_column(Date)
    expiry_date: Mapped[date] = mapped_column(Date)

    vendor: Mapped[Vendor] = relationship(back_populates="purchase_orders")

    @property
    def remaining_amount(self) -> Decimal:
        return self.total_amount - self.invoiced_amount_to_date


class InvoiceRun(Base):
    __tablename__ = "invoice_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    filename: Mapped[str] = mapped_column(String(512))
    file_hash: Mapped[str] = mapped_column(String(64), index=True)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    status: Mapped[RunStatus] = mapped_column(_enum(RunStatus), default=RunStatus.PROCESSING, index=True)
    decision_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence_score: Mapped[Decimal | None] = mapped_column(Money(5, 2), nullable=True)  # 0.00-100.00
    extraction_mode: Mapped[ExtractionMode | None] = mapped_column(_enum(ExtractionMode), nullable=True)
    extracted_data: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    matched_po_number: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    math_audit: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    rule_violations: Mapped[list | None] = mapped_column(JSON, nullable=True)
    drafted_action_email: Mapped[str | None] = mapped_column(Text, nullable=True)
    processing_time_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_cost_inr: Mapped[Decimal | None] = mapped_column(Money(12, 6), nullable=True)

    # Denormalised lookup columns (fast duplicate checks + metrics) and HITL audit trail.
    vendor_id: Mapped[int | None] = mapped_column(ForeignKey("vendors.id"), nullable=True, index=True)
    invoice_number: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    grand_total: Mapped[Decimal | None] = mapped_column(Money(12, 2), nullable=True)
    auto_decided: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    resolved_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolution_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # How the invoice arrived: {"channel": "upload" | "sample" | "email", "from", "subject", ...}
    intake: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Set when this run was re-run: the newer run replaces it in metrics, exports and duplicate checks.
    superseded_by: Mapped[int | None] = mapped_column(Integer, nullable=True)

    stage_events: Mapped[list[RunStageEvent]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="RunStageEvent.stage_index"
    )


class RunStageEvent(Base):
    __tablename__ = "run_stage_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("invoice_runs.id", ondelete="CASCADE"), index=True)
    stage_index: Mapped[int] = mapped_column(Integer)
    stage_name: Mapped[str] = mapped_column(String(64))
    status: Mapped[StageStatus] = mapped_column(_enum(StageStatus), default=StageStatus.RUNNING)
    detail_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    run: Mapped[InvoiceRun] = relationship(back_populates="stage_events")


class PolicyFeedbackRule(Base):
    __tablename__ = "policy_feedback_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vendor_id: Mapped[int | None] = mapped_column(ForeignKey("vendors.id"), nullable=True, index=True)
    rule_text: Mapped[str] = mapped_column(Text)
    structured_override: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_by: Mapped[str] = mapped_column(String(128), default="ap.reviewer")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
