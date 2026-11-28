"""Exact money handling. Floats are never used for currency anywhere in AP Sentinel."""

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from sqlalchemy import Numeric, String
from sqlalchemy.types import TypeDecorator

CENT = Decimal("0.01")


def to_money(value) -> Decimal:
    """Coerce str/int/Decimal to a 2dp Decimal. Floats are rejected on purpose."""
    if isinstance(value, float):
        raise TypeError("Refusing float for money; pass str, int or Decimal")
    if isinstance(value, Decimal):
        d = value
    else:
        try:
            d = Decimal(str(value).replace(",", "").strip())
        except InvalidOperation as exc:
            raise ValueError(f"Not a money value: {value!r}") from exc
    return d.quantize(CENT, rounding=ROUND_HALF_UP)


def group_indian(digits: str) -> str:
    """"12345678" -> "1,23,45,678" (last three digits, then pairs)."""
    if len(digits) <= 3:
        return digits
    head, tail = digits[:-3], digits[-3:]
    pairs = []
    while head:
        pairs.append(head[-2:])
        head = head[:-2]
    return ",".join([*reversed(pairs), tail])


def fmt_money(value, currency: str | None = None) -> str:
    """Display form for messages: ₹1,23,456.00, or "USD 1,23,456.00" for a foreign-currency invoice."""
    d = to_money(value)
    whole, frac = f"{abs(d):.2f}".split(".")
    code = (currency or "INR").strip().upper()
    prefix = "₹" if code == "INR" else f"{code} "
    return f"{'-' if d < 0 else ''}{prefix}{group_indian(whole)}.{frac}"


_WRONG_RUPEE = re.compile("(?:†|\\bINR\\b|\\bRs\\.)[ \\t]*(?=\\d)")


def restore_rupee_sign(text: str) -> str:
    """Small models sometimes write a dagger, "INR" or "Rs." where the rupee sign belongs before an amount."""
    return _WRONG_RUPEE.sub("₹", text)


class Money(TypeDecorator):
    """Numeric(precision, scale) that is exact on every backend.

    On Postgres/MySQL this is a real NUMERIC(12, 2). SQLite has no exact decimal type
    (NUMERIC affinity can silently coerce to REAL), so there we persist the canonical
    string form and convert back to Decimal on read.
    """

    impl = Numeric
    cache_ok = True

    def __init__(self, precision: int = 12, scale: int = 2, **kw):
        self.precision = precision
        self.scale = scale
        self.quant = Decimal(1).scaleb(-scale)
        super().__init__(precision=precision, scale=scale, asdecimal=True, **kw)

    def load_dialect_impl(self, dialect):
        if dialect.name == "sqlite":
            return dialect.type_descriptor(String(self.precision + 4))
        return dialect.type_descriptor(Numeric(self.precision, self.scale, asdecimal=True))

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if isinstance(value, float):
            raise TypeError("Refusing float for Money column; pass str or Decimal")
        d = Decimal(str(value)).quantize(self.quant, rounding=ROUND_HALF_UP)
        return str(d) if dialect.name == "sqlite" else d

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return Decimal(str(value)).quantize(self.quant, rounding=ROUND_HALF_UP)
