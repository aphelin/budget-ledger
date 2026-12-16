"""Recurring subscription cadence math, formatting, and run-rate normalization."""

from __future__ import annotations

from calendar import monthrange
from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from ledger.fx import quantize_money
from ledger.schemas import CadenceUnit

_MONTH_ABBR = (
    "",
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)
_MONTH_FULL = (
    "",
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
def _coerce_date(value: object) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        return date.fromisoformat(value)
    return None


def _coerce_uuid(value: object) -> UUID:
    if isinstance(value, UUID):
        return value
    return UUID(str(value))


def _ordinal(day: int) -> str:
    if 11 <= (day % 100) <= 13:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
    return f"{day}{suffix}"


def _add_months(year: int, month: int, delta_months: int) -> tuple[int, int]:
    total = (year * 12 + (month - 1)) + delta_months
    new_year, zero_month = divmod(total, 12)
    return new_year, zero_month + 1


def _clamped_date(year: int, month: int, day: int) -> date:
    if year < 1 or year > 9999:
        raise ValueError("Billing date exceeds the supported calendar range (year 9999).")
    safe_month = min(max(1, month), 12)
    max_day = monthrange(year, safe_month)[1]
    return date(year, safe_month, min(max(1, day), max_day))


def format_cadence_label(
    unit: CadenceUnit,
    interval: int = 1,
    billing_day: int | None = None,
    billing_month: int | None = None,
) -> str:
    step = max(1, int(interval))
    if unit == "day":
        return "Daily" if step == 1 else f"Every {step} days"
    if unit == "week":
        return "Weekly" if step == 1 else f"Every {step} weeks"
    if unit == "month":
        return "Monthly" if step == 1 else f"Every {step} months"
    if unit == "year":
        base = "Yearly" if step == 1 else f"Every {step} years"
        if billing_month is not None and 1 <= billing_month <= 12:
            month_name = _MONTH_ABBR[billing_month]
            if billing_day is not None and 1 <= billing_day <= 31:
                return f"{base} · {month_name} {billing_day}"
            return f"{base} · {month_name}"
        return base
    return "Recurring"


def format_schedule_summary(
    unit: CadenceUnit,
    interval: int = 1,
    billing_day: int | None = None,
    billing_month: int | None = None,
) -> str:
    step = max(1, int(interval))
    if unit == "day":
        return "Charged daily" if step == 1 else f"Charged every {step} days"
    if unit == "week":
        return "Charged weekly" if step == 1 else f"Charged every {step} weeks"
    if unit == "month":
        if step == 1:
            if billing_day is not None and 1 <= billing_day <= 31:
                return f"Charged monthly on the {_ordinal(billing_day)}"
            return "Charged monthly"
        if billing_day is not None and 1 <= billing_day <= 31:
            return f"Charged every {step} months on the {_ordinal(billing_day)}"
        return f"Charged every {step} months"
    if unit == "year":
        if step == 1:
            if (
                billing_month is not None
                and 1 <= billing_month <= 12
                and billing_day is not None
                and 1 <= billing_day <= 31
            ):
                return f"Charged every {_ordinal(billing_day)} of {_MONTH_FULL[billing_month]}"
            if billing_month is not None and 1 <= billing_month <= 12:
                return f"Charged yearly in {_MONTH_FULL[billing_month]}"
            return "Charged yearly"
        if (
            billing_month is not None
            and 1 <= billing_month <= 12
            and billing_day is not None
            and 1 <= billing_day <= 31
        ):
            return (
                f"Charged every {step} years on the {_ordinal(billing_day)} "
                f"of {_MONTH_FULL[billing_month]}"
            )
        if billing_month is not None and 1 <= billing_month <= 12:
            return f"Charged every {step} years in {_MONTH_FULL[billing_month]}"
        return f"Charged every {step} years"
    return "Charged recurringly"


def first_occurrence(
    start_on: date,
    cadence_unit: CadenceUnit,
    cadence_interval: int = 1,
    billing_day: int | None = None,
    billing_month: int | None = None,
) -> date:
    """Resolve the first matching billing date on or after ``start_on``."""
    _ = cadence_interval
    if cadence_unit in ("day", "week"):
        return start_on
    if cadence_unit == "month":
        if billing_day is None:
            return start_on
        candidate = _clamped_date(start_on.year, start_on.month, billing_day)
        if candidate < start_on:
            next_year, next_month = _add_months(start_on.year, start_on.month, 1)
            candidate = _clamped_date(next_year, next_month, billing_day)
        return candidate
    if cadence_unit == "year":
        target_month = billing_month if billing_month is not None else start_on.month
        target_day = billing_day if billing_day is not None else start_on.day
        candidate = _clamped_date(start_on.year, target_month, target_day)
        if candidate < start_on:
            candidate = _clamped_date(start_on.year + 1, target_month, target_day)
        return candidate
    return start_on


def next_occurrence(
    current: date,
    cadence_unit: CadenceUnit,
    cadence_interval: int = 1,
    billing_day: int | None = None,
    billing_month: int | None = None,
) -> date:
    """Advance ``current`` by one billing cycle with zero short-month drift."""
    step = max(1, int(cadence_interval))
    try:
        if cadence_unit == "day":
            return current + timedelta(days=step)
        if cadence_unit == "week":
            return current + timedelta(days=7 * step)
        if cadence_unit == "month":
            next_year, next_month = _add_months(current.year, current.month, step)
            target_day = billing_day if billing_day is not None else current.day
            return _clamped_date(next_year, next_month, target_day)
        if cadence_unit == "year":
            next_year = current.year + step
            target_month = billing_month if billing_month is not None else current.month
            target_day = billing_day if billing_day is not None else current.day
            return _clamped_date(next_year, target_month, target_day)
        return current + timedelta(days=30 * step)
    except OverflowError as exc:
        raise ValueError("Billing date exceeds the supported calendar range (year 9999).") from exc


def _advance_to_or_after(
    candidate: date,
    target: date,
    cadence_unit: CadenceUnit,
    cadence_interval: int = 1,
    billing_day: int | None = None,
    billing_month: int | None = None,
) -> date:
    """Jump ``candidate`` in O(1) to the first occurrence on or after ``target``."""
    if candidate >= target:
        return candidate
    step = max(1, int(cadence_interval))
    try:
        if cadence_unit == "day":
            delta_days = (target - candidate).days
            steps = (delta_days + step - 1) // step
            return candidate + timedelta(days=steps * step)
        if cadence_unit == "week":
            span = 7 * step
            delta_days = (target - candidate).days
            steps = (delta_days + span - 1) // span
            return candidate + timedelta(days=steps * span)
        if cadence_unit == "month":
            target_day = billing_day if billing_day is not None else candidate.day
            diff_months = (target.year - candidate.year) * 12 + (target.month - candidate.month)
            cycles = max(0, diff_months // step)
            jump_year, jump_month = _add_months(candidate.year, candidate.month, cycles * step)
            jumped = _clamped_date(jump_year, jump_month, target_day)
            if jumped < target:
                jumped = next_occurrence(jumped, "month", step, target_day, None)
            return jumped
        if cadence_unit == "year":
            target_month = billing_month if billing_month is not None else candidate.month
            target_day = billing_day if billing_day is not None else candidate.day
            diff_years = target.year - candidate.year
            cycles = max(0, diff_years // step)
            jumped = _clamped_date(candidate.year + cycles * step, target_month, target_day)
            if jumped < target:
                jumped = next_occurrence(jumped, "year", step, target_day, target_month)
            return jumped
        span = 30 * step
        delta_days = (target - candidate).days
        steps = (delta_days + span - 1) // span
        return candidate + timedelta(days=steps * span)
    except OverflowError as exc:
        raise ValueError("Billing date exceeds the supported calendar range (year 9999).") from exc


def cycle_match_window(cadence_unit: CadenceUnit, cadence_interval: int = 1) -> timedelta:
    """Return how far a charge date may sit from a billing date and still pay that cycle.

    The window stays under half of the shortest possible cycle, so it never reaches two
    billing dates at once.
    """
    shortest_days = {"day": 1, "week": 7, "month": 28, "year": 365}.get(cadence_unit, 1)
    return timedelta(days=(shortest_days * max(1, int(cadence_interval)) - 1) // 2)


def monthly_equivalent_amount(
    base_amount: Decimal,
    cadence_unit: CadenceUnit,
    cadence_interval: int = 1,
    *,
    currency: str = "USD",
) -> Decimal:
    """Normalize a charge in ``currency`` into a monthly run-rate, rounded to its minor unit."""
    amt = Decimal(str(base_amount))
    interval = Decimal(max(1, int(cadence_interval)))
    if cadence_unit == "day":
        val = (amt * Decimal("30.4375")) / interval
    elif cadence_unit == "week":
        val = (amt * Decimal("52")) / (Decimal("12") * interval)
    elif cadence_unit == "month":
        val = amt / interval
    elif cadence_unit == "year":
        val = amt / (Decimal("12") * interval)
    else:
        val = amt
    return quantize_money(val, currency)


def annual_equivalent_amount(
    base_amount: Decimal,
    cadence_unit: CadenceUnit,
    cadence_interval: int = 1,
    *,
    currency: str = "USD",
) -> Decimal:
    """Normalize a charge in ``currency`` into an annual run-rate, rounded to its minor unit."""
    amt = Decimal(str(base_amount))
    interval = Decimal(max(1, int(cadence_interval)))
    if cadence_unit == "day":
        val = (amt * Decimal("365.25")) / interval
    elif cadence_unit == "week":
        val = (amt * Decimal("52")) / interval
    elif cadence_unit == "month":
        val = (amt * Decimal("12")) / interval
    elif cadence_unit == "year":
        val = amt / interval
    else:
        val = amt * Decimal("12")
    return quantize_money(val, currency)
