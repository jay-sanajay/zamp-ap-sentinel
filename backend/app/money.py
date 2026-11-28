"""Exact money handling. Floats are never used for currency anywhere in AP Sentinel."""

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
