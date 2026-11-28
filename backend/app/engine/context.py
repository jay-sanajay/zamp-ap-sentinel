"""Shared state passed through the pipeline stages."""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from ..models import ExtractionMode, StageStatus
from .costs import CostMeter


class Severity(str, enum.Enum):
    BLOCK = "BLOCK"  # forces REJECTED
    REVIEW = "REVIEW"  # forces NEEDS_REVIEW
    INFO = "INFO"  # recorded, no effect on decision


@dataclass
class Violation:
    code: str
    severity: Severity
    stage: str
    message: str
    expected: str | None = None
    actual: str | None = None
    delta: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity.value,
            "stage": self.stage,
            "message": self.message,
            "expected": self.expected,
            "actual": self.actual,
            "delta": self.delta,
        }


@dataclass
class StageResult:
    status: StageStatus
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass
class RunContext:
    run_id: int
    filename: str
    pdf_bytes: bytes
    file_hash: str = ""

    # Stage 1
    extraction_mode: ExtractionMode | None = None
    text: str = ""
    page_images: list[bytes] = field(default_factory=list)
    page_count: int = 0

    # Stage 2 (raw LLM output, money still strings)
    extracted: dict[str, Any] | None = None
    field_confidence: dict[str, float] = field(default_factory=dict)

    # Stage 3 (parsed Decimals)
    money: dict[str, Decimal | None] = field(default_factory=dict)
    lines: list[dict[str, Any]] = field(default_factory=list)
    math_audit: dict[str, Any] = field(default_factory=dict)

    # Stage 4
    vendor_id: int | None = None
    vendor_name: str | None = None
    vendor_status: str | None = None

    # Stage 5
    po_number: str | None = None
    po_match_method: str | None = None
    po_match_confidence: Decimal | None = None
    policy: dict[str, Any] = field(default_factory=dict)

    violations: list[Violation] = field(default_factory=list)
    cost: CostMeter = field(default_factory=CostMeter)

    def flag(self, code: str, severity: Severity, stage: str, message: str, **kw: str | None) -> Violation:
        v = Violation(code=code, severity=severity, stage=stage, message=message, **kw)
        self.violations.append(v)
        return v

    def has(self, severity: Severity) -> bool:
        return any(v.severity == severity for v in self.violations)

    def stage_status(self, stage: str, default: StageStatus = StageStatus.PASSED) -> StageStatus:
        sev = {v.severity for v in self.violations if v.stage == stage}
        if Severity.BLOCK in sev:
            return StageStatus.FAILED
        if Severity.REVIEW in sev:
            return StageStatus.WARNING
        return default
