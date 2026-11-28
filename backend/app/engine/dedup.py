"""Stage 4: Vendor resolution & 2-tier duplicate detection."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from difflib import SequenceMatcher
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import InvoiceRun, RunStatus, StageStatus, Vendor, VendorStatus
from ..money import fmt_money
from .context import RunContext, Severity, StageResult
from .validator import parse_date, parse_money, parse_qty

STAGE = "VENDOR_DEDUP"
FUZZY_THRESHOLD = 0.85
NEAR_DUP_WINDOW_DAYS = 14
NEAR_DUP_LINE_OVERLAP = 0.85

_SUFFIXES = r"\b(inc|incorporated|llc|ltd|limited|co|company|corp|corporation|plc|gmbh|pvt|the)\b"


def normalize_name(name: str) -> str:
    s = name.lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    s = re.sub(_SUFFIXES, " ", s)
    return re.sub(r"\s+", " ", s).strip()


def normalize_invoice_number(num: str | None) -> str | None:
    if not num:
        return None
    return re.sub(r"[^A-Z0-9]", "", num.upper()) or None


@dataclass
class VendorMatch:
    vendor: Vendor | None
    method: str
    score: float
    candidate: str | None = None


def match_vendor(name: str | None, tax_id: str | None, vendors: list[Vendor]) -> VendorMatch:
    if tax_id:
        tid = re.sub(r"[^0-9A-Z]", "", tax_id.upper())
        for v in vendors:
            if re.sub(r"[^0-9A-Z]", "", v.tax_id.upper()) == tid:
                return VendorMatch(v, "TAX_ID", 1.0, v.tax_id)
    if not name:
        return VendorMatch(None, "NONE", 0.0)
    target = normalize_name(name)
    best = VendorMatch(None, "NONE", 0.0)
    for v in vendors:
        for label in [v.legal_name, *(v.aliases or [])]:
            cand = normalize_name(label)
            if cand == target:
                return VendorMatch(v, "EXACT" if label == v.legal_name else "ALIAS", 1.0, label)
            score = SequenceMatcher(None, target, cand).ratio()
            if score > best.score:
                best = VendorMatch(v, "FUZZY", score, label)
    if best.score >= FUZZY_THRESHOLD:
        return best
    return VendorMatch(None, "NONE", best.score, best.candidate)


def _line_key_match(a: dict, b: dict) -> bool:
    if a.get("total") is None or a.get("total") != b.get("total"):
        return False
    if a.get("sku") and b.get("sku"):
        return a["sku"] == b["sku"]
    da, db = normalize_name(a.get("description") or ""), normalize_name(b.get("description") or "")
    return SequenceMatcher(None, da, db).ratio() >= 0.8


def line_overlap(a: list[dict], b: list[dict]) -> float:
    """Share of line items (by SKU/description AND exact amount) common to both invoices."""
    if not a or not b:
        return 0.0
    unused = list(b)
    matched = 0
    for li in a:
        for j, other in enumerate(unused):
            if _line_key_match(li, other):
                matched += 1
                unused.pop(j)
                break
    return matched / max(len(a), len(b))


@dataclass
class InvoiceFingerprint:
    run_id: int | None
    file_hash: str
    vendor_id: int | None
    invoice_number: str | None
    grand_total: Decimal | None
    invoice_date: date | None
    lines: list[dict[str, Any]]


def find_duplicates(current: InvoiceFingerprint, priors: list[InvoiceFingerprint]) -> dict[str, list[dict]]:
    tier1, tier2 = [], []
    cur_num = normalize_invoice_number(current.invoice_number)
    for p in priors:
        if p.run_id == current.run_id:
            continue
        if p.file_hash == current.file_hash:
            tier1.append({"run_id": p.run_id, "reason": "identical file (SHA-256)", "invoice_number": p.invoice_number})
            continue
        if current.vendor_id is None or p.vendor_id != current.vendor_id:
            continue
        if cur_num and cur_num == normalize_invoice_number(p.invoice_number):
            tier1.append({"run_id": p.run_id, "reason": "same vendor + invoice number", "invoice_number": p.invoice_number})
            continue
        if (
            current.grand_total is not None
            and p.grand_total == current.grand_total
            and current.invoice_date and p.invoice_date
            and abs((current.invoice_date - p.invoice_date).days) <= NEAR_DUP_WINDOW_DAYS
        ):
            overlap = line_overlap(current.lines, p.lines)
            if overlap > NEAR_DUP_LINE_OVERLAP:
                tier2.append({
                    "run_id": p.run_id,
                    "invoice_number": p.invoice_number,
                    "grand_total": str(p.grand_total),
                    "days_apart": abs((current.invoice_date - p.invoice_date).days),
                    "line_overlap": round(overlap, 4),
                })
    return {"tier1": tier1, "tier2": tier2}


def _fingerprint_from_run(r: InvoiceRun) -> InvoiceFingerprint:
    data = r.extracted_data or {}
    lines = [
        {"sku": li.get("sku"), "description": li.get("description"),
         "qty": parse_qty(li.get("qty")), "total": parse_money(li.get("total"))}
        for li in data.get("line_items") or []
    ]
    return InvoiceFingerprint(
        run_id=r.id,
        file_hash=r.file_hash,
        vendor_id=r.vendor_id,
        invoice_number=r.invoice_number or data.get("invoice_number"),
        grand_total=r.grand_total if r.grand_total is not None else parse_money(data.get("grand_total")),
        invoice_date=parse_date(data.get("invoice_date")),
        lines=lines,
    )


async def run(ctx: RunContext, session: AsyncSession) -> StageResult:
    data = ctx.extracted or {}
    vendors = list((await session.execute(select(Vendor))).scalars())
    vm = match_vendor(data.get("vendor_name"), data.get("vendor_tax_id"), vendors)
    detail: dict[str, Any] = {"vendor_match": {"method": vm.method, "score": round(vm.score, 3), "matched_label": vm.candidate}}

    if vm.vendor is None:
        if data.get("vendor_name"):
            ctx.flag("UNKNOWN_VENDOR", Severity.BLOCK, STAGE,
                     f"Vendor '{data.get('vendor_name')}' is not in the approved vendor master",
                     actual=data.get("vendor_name"))
    else:
        v = vm.vendor
        ctx.vendor_id, ctx.vendor_name, ctx.vendor_status = v.id, v.legal_name, v.status.value
        detail["vendor"] = {"id": v.id, "legal_name": v.legal_name, "status": v.status.value}
        if v.status == VendorStatus.SUSPENDED:
            ctx.flag("VENDOR_SUSPENDED", Severity.BLOCK, STAGE, f"{v.legal_name} is SUSPENDED; payments are blocked")
        bank = (data.get("bank_last4") or "").strip()
        if bank and bank != v.bank_last4:
            ctx.flag("BANK_MISMATCH", Severity.REVIEW, STAGE,
                     f"Remit-to account ends {bank}; vendor master has {v.bank_last4}",
                     expected=v.bank_last4, actual=bank)

    rows = (await session.execute(
        select(InvoiceRun).where(InvoiceRun.id != ctx.run_id, InvoiceRun.status != RunStatus.REJECTED,
                                 InvoiceRun.superseded_by.is_(None))  # a re-run replaces its original
    )).scalars()
    priors = [_fingerprint_from_run(r) for r in rows]
    current = InvoiceFingerprint(
        run_id=ctx.run_id, file_hash=ctx.file_hash, vendor_id=ctx.vendor_id,
        invoice_number=data.get("invoice_number"), grand_total=ctx.money.get("grand_total"),
        invoice_date=parse_date(data.get("invoice_date")), lines=ctx.lines,
    )
    dups = find_duplicates(current, priors)
    detail["duplicates"] = dups
    for d in dups["tier1"]:
        ctx.flag("DUPLICATE_INVOICE", Severity.BLOCK, STAGE,
                 f"Duplicate of run #{d['run_id']} ({d['invoice_number']}): {d['reason']}")
    for d in dups["tier2"]:
        ctx.flag("NEAR_DUPLICATE", Severity.REVIEW, STAGE,
                 (f"Possible re-billing: matches run #{d['run_id']} ({d['invoice_number']}) - same total "
                  f"{fmt_money(d['grand_total'], data.get('currency'))}, {d['days_apart']} days apart, {int(d['line_overlap'] * 100)}% line overlap"),
                 expected=d["invoice_number"], actual=data.get("invoice_number"))

    return StageResult(ctx.stage_status(STAGE), detail)
