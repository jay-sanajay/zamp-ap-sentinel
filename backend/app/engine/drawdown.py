"""Atomic PO drawdown (optimistic concurrency: compare-and-swap on invoiced_amount_to_date)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import POStatus, PurchaseOrder
from .matcher import check_drawdown


class DrawdownConflict(RuntimeError):
    pass


async def apply_po_drawdown(session: AsyncSession, po_number: str, amount: Decimal, *,
                            pct: Decimal, abs_cap: Decimal, enforce_ceiling: bool = True,
                            attempts: int = 3) -> dict[str, Any]:
    """Add `amount` to the PO's invoiced total. Caller commits. Raises DrawdownConflict on breach."""
    for _ in range(attempts):
        po = (await session.execute(
            select(PurchaseOrder).where(PurchaseOrder.po_number == po_number).execution_options(populate_existing=True)
        )).scalar_one()
        if po.status == POStatus.CLOSED and enforce_ceiling:
            raise DrawdownConflict(f"{po_number} is CLOSED")
        check = check_drawdown(po.total_amount, po.invoiced_amount_to_date, amount, pct, abs_cap)
        if enforce_ceiling and not check["passed"]:
            raise DrawdownConflict(f"{po_number} would exceed its ceiling by {check['over_ceiling_by']}")
        old = po.invoiced_amount_to_date
        new = old + amount
        status = POStatus.CLOSED if new >= po.total_amount else POStatus.PARTIALLY_INVOICED
        result = await session.execute(
            update(PurchaseOrder)
            .where(PurchaseOrder.id == po.id, PurchaseOrder.invoiced_amount_to_date == old)
            .values(invoiced_amount_to_date=new, status=status)
            .execution_options(synchronize_session=False)
        )
        if result.rowcount == 1:
            return {**check, "new_invoiced_to_date": str(new), "new_status": status.value}
    raise DrawdownConflict(f"{po_number} was modified concurrently; retry")
