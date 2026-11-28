"""Token accounting and estimated paid-equivalent cost in rupees (Decimal, per-million-token prices)."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

MTOK = Decimal(1_000_000)

# Calls run on the Gemini free tier (actual spend ₹0). We still meter tokens and report what the
# same traffic would cost on a paid tier, using one flat estimate: rupees per million tokens (in, out),
# i.e. the provider's list price converted at an assumed ₹88 per US dollar.
PAID_EQUIVALENT_PRICE: tuple[Decimal, Decimal] = (Decimal("26.40"), Decimal("220.00"))
PRICING: dict[str, tuple[Decimal, Decimal]] = {"offline": (Decimal("0"), Decimal("0"))}
COST_QUANT = Decimal("0.000001")


def raw_cost(model: str, input_tokens: int, output_tokens: int) -> Decimal:
    price_in, price_out = PRICING.get(model, PAID_EQUIVALENT_PRICE)
    return (Decimal(input_tokens) * price_in + Decimal(output_tokens) * price_out) / MTOK


def call_cost(model: str, input_tokens: int, output_tokens: int) -> Decimal:
    return raw_cost(model, input_tokens, output_tokens).quantize(COST_QUANT, rounding=ROUND_HALF_UP)


@dataclass
class Usage:
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    purpose: str = ""

    @property
    def cost_inr(self) -> Decimal:
        return call_cost(self.model, self.input_tokens, self.output_tokens)


@dataclass
class CostMeter:
    calls: list[Usage] = field(default_factory=list)

    def add(self, usage: Usage | None) -> None:
        if usage is not None:
            self.calls.append(usage)

    @property
    def total_inr(self) -> Decimal:
        # sum unrounded per-call costs, round once (no per-call rounding drift)
        raw = sum((raw_cost(c.model, c.input_tokens, c.output_tokens) for c in self.calls), Decimal("0"))
        return raw.quantize(COST_QUANT, rounding=ROUND_HALF_UP)

    def breakdown(self) -> list[dict]:
        return [
            {
                "purpose": c.purpose,
                "model": c.model,
                "input_tokens": c.input_tokens,
                "output_tokens": c.output_tokens,
                "cost_inr": str(c.cost_inr),
                "cost_basis": "paid_equivalent_estimate",
            }
            for c in self.calls
        ]
