"""Learned policy memory: overlay HITL PolicyFeedbackRule overrides onto vendor defaults."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import PolicyFeedbackRule, Vendor
from .schemas_llm import WAIVABLE_RULES
from .validator import parse_money

DEFAULT_PCT = Decimal("2.00")
DEFAULT_ABS = Decimal("8000.00")


def clean_override(raw: dict[str, Any]) -> dict[str, Any]:
    """Sanitise LLM-parsed overrides: exact decimal strings, whitelist of waivable rules."""
    out: dict[str, Any] = {}
    for key in ("tolerance_pct", "tolerance_abs", "max_freight_abs", "auto_approve_limit"):
        val = parse_money(raw.get(key))
        if val is not None and val >= 0:
            out[key] = str(val)
    waive = [r for r in (raw.get("waive_rules") or []) if r in WAIVABLE_RULES]
    if waive:
        out["waive_rules"] = sorted(set(waive))
    if raw.get("summary"):
        out["summary"] = str(raw["summary"])[:500]
    return out


def build_policy(vendor: Vendor | None, rules: list[PolicyFeedbackRule]) -> dict[str, Any]:
    policy: dict[str, Any] = {
        "tolerance_pct": vendor.default_tolerance_pct if vendor else DEFAULT_PCT,
        "tolerance_abs": vendor.default_tolerance_abs if vendor else DEFAULT_ABS,
        "max_freight_abs": Decimal("0.00"),
        "auto_approve_limit": None,
        "waive_rules": set(),
        "applied_rules": [],
        "source": "vendor_default" if vendor else "system_default",
    }
    # global rules first, then vendor-specific rules so the most specific wins
    for rule in sorted(rules, key=lambda r: (r.vendor_id is not None, r.created_at, r.id)):
        o = rule.structured_override or {}
        for key in ("tolerance_pct", "tolerance_abs", "max_freight_abs", "auto_approve_limit"):
            if o.get(key) is not None:
                policy[key] = Decimal(str(o[key]))
        policy["waive_rules"] |= set(o.get("waive_rules") or [])
        policy["applied_rules"].append({"id": rule.id, "rule_text": rule.rule_text, "vendor_id": rule.vendor_id})
    return policy


def policy_for_display(policy: dict[str, Any]) -> dict[str, Any]:
    return {
        k: (sorted(v) if isinstance(v, set) else (str(v) if isinstance(v, Decimal) else v))
        for k, v in policy.items()
    }


async def load_policy(session: AsyncSession, vendor_id: int | None) -> dict[str, Any]:
    vendor = await session.get(Vendor, vendor_id) if vendor_id else None
    stmt = select(PolicyFeedbackRule).where(PolicyFeedbackRule.active.is_(True))
    stmt = stmt.where(or_(PolicyFeedbackRule.vendor_id.is_(None), PolicyFeedbackRule.vendor_id == vendor_id)) \
        if vendor_id else stmt.where(PolicyFeedbackRule.vendor_id.is_(None))
    rules = list((await session.execute(stmt)).scalars())
    return build_policy(vendor, rules)
