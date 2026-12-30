"""Validate financial values before writing them to SQLite."""

from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, localcontext

MIN_PAISE = -2**63
MAX_PAISE = 2**63 - 1
CENT = Decimal("0.01")


def to_paise(value, *, minimum=MIN_PAISE):
    """Convert an INR value to exact SQLite-compatible integer paise."""
    if isinstance(value, bool) or not isinstance(value, (str, int, Decimal)):
        raise ValueError("Use a decimal string, Decimal, or integer for INR amounts.")
    try:
        amount = Decimal(value)
        if not amount.is_finite():
            raise ValueError("Enter a finite INR amount.")
        with localcontext() as context:
            context.prec = 24
            if amount < Decimal(minimum).scaleb(-2) or amount > Decimal(MAX_PAISE).scaleb(-2):
                raise ValueError("INR amount is outside the allowed range.")
            rounded = amount.quantize(CENT)
            if amount != rounded:
                raise ValueError("INR amounts cannot contain fractions of a paise.")
            return int(rounded.scaleb(2))
    except InvalidOperation as error:
        raise ValueError("Enter a valid INR amount.") from error


def to_inr(paise):
    if isinstance(paise, bool) or not isinstance(paise, int):
        raise ValueError("Paise must be an integer.")
    return Decimal(f"{paise}e-2")


def local_date(value):
    """Require an actual date and its canonical YEAR-MONTH-DAY spelling."""
    if isinstance(value, date) and not isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, str):
        try:
            parsed = date.fromisoformat(value)
            if parsed.isoformat() == value:
                return value
        except ValueError:
            pass
    raise ValueError("Enter a valid date in YYYY-MM-DD format.")


def month_start(value):
    month = local_date(value)
    if not month.endswith("-01"):
        raise ValueError("Use the first day of the month.")
    return month


def utc_timestamp(value=None):
    """Return UTC with fixed precision. Accept an aware date-time when supplied."""
    moment = datetime.now(timezone.utc) if value is None else value
    if isinstance(moment, str):
        try:
            moment = datetime.fromisoformat(moment)
        except ValueError as error:
            raise ValueError("Enter a valid timestamp with a UTC offset.") from error
    if not isinstance(moment, datetime) or moment.utcoffset() is None:
        raise ValueError("Enter a timestamp with a UTC offset.")
    return moment.astimezone(timezone.utc).isoformat(timespec="microseconds")


def required_text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Enter a nonblank text value.")
    return value.strip()
