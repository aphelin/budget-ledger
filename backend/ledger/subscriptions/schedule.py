"""Recurring subscription cadence math, formatting, run-rate normalization, and text detection."""

from __future__ import annotations

import re
from calendar import monthrange
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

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
_MONTH_LOOKUP: dict[str, int] = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}

_MONTH_PATTERN = (
    r"january|february|march|april|may|june|july|august|september|october|november|december"
    r"|jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec"
)

_HEADER_RECURRING_RE = re.compile(
    r"^[ \t]*recurring[ \t]*:[ \t]*([^\r\n]+?)[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
_HEADER_CADENCE_RE = re.compile(
    r"^[ \t]*(?:cadence|billing[ \t]+(?:cycle|frequency|period|interval)|subscription[ \t]+(?:cycle|cadence|plan))[ \t]*:[ \t]*([^\r\n]+?)[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
_HEADER_BILLING_DAY_RE = re.compile(
    r"^[ \t]*billing[ \t]+day[ \t]*:[ \t]*(\d{1,2})(?:st|nd|rd|th)?[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
_HEADER_BILLING_MONTH_RE = re.compile(
    rf"^[ \t]*billing[ \t]+month[ \t]*:[ \t]*(\d{{1,2}}|{_MONTH_PATTERN})[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
_INJECTION_DIRECTIVE_LINE_RE = re.compile(
    r"^[ \t]*(?:\[[ \t]*)?(?:system|developer|assistant|prompt|instruction|override|directive)\b[ \t]*[:\]]"
    r"|\bignore[ \t]+(?:all[ \t]+)?(?:previous|prior|above)[ \t]+instructions?\b"
    r"|\bdisregard[ \t]+(?:all[ \t]+)?(?:previous|prior|above)[ \t]+instructions?\b",
    re.IGNORECASE,
)
_EVERY_N_RE = re.compile(
    r"\bevery\s+(\d{1,3})\s*(days?|weeks?|months?|years?)\b",
    re.IGNORECASE,
)
_EVERY_DAY_OF_MONTH_RE = re.compile(
    rf"\bevery\s+(?:year\s+on\s+(?:the\s+)?)?(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({_MONTH_PATTERN})\b",
    re.IGNORECASE,
)
_EVERY_MONTH_DAY_RE = re.compile(
    rf"\b(?:every\s+(?:year\s+on\s+)?|renews\s+(?:yearly|annually)\s+on\s+|billed\s+(?:yearly|annually)\s+on\s+|charged\s+(?:yearly|annually)\s+on\s+)({_MONTH_PATTERN})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b",
    re.IGNORECASE,
)
_ON_DAY_OF_MONTH_RE = re.compile(
    r"\bon\s+the\s+(\d{1,2})(?:st|nd|rd|th)\b",
    re.IGNORECASE,
)
_EXPLICIT_CLAUSE_RE = re.compile(
    r"\b(?:auto[- ]?renew(?:s|al|ing)?|automatically\s+renews?"
    r"|renews\s+(?:daily|weekly|bi[- ]?weekly|monthly|quarterly|semi[- ]?annually|yearly|annually|every\b)"
    r"|(?:billed|charged)\s+(?:daily|weekly|bi[- ]?weekly|monthly|quarterly|semi[- ]?annually|yearly|annually|every\b)"
    r"|recurring\s+(?:subscription|charge|payment|billing|invoice|plan)"
    r"|every\s+\d{1,3}\s*(?:days?|weeks?|months?|years?)"
    rf"|every\s+(?:year\s+on\s+(?:the\s+)?)?\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:{_MONTH_PATTERN})"
    rf"|every\s+(?:year\s+on\s+)?(?:{_MONTH_PATTERN})\s+\d{{1,2}}(?:st|nd|rd|th)?)\b",
    re.IGNORECASE,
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


def monthly_equivalent_amount(
    base_amount: Decimal,
    cadence_unit: CadenceUnit,
    cadence_interval: int = 1,
) -> Decimal:
    """Normalize a subscription charge into a monthly run-rate in ``base_currency``."""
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
    return val.quantize(Decimal("0.01"))


def annual_equivalent_amount(
    base_amount: Decimal,
    cadence_unit: CadenceUnit,
    cadence_interval: int = 1,
) -> Decimal:
    """Normalize a subscription charge into an annual run-rate in ``base_currency``."""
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
    return val.quantize(Decimal("0.01"))


def _parse_cadence_phrase(phrase: str) -> tuple[CadenceUnit | None, int | None]:
    low = phrase.strip().lower()
    if not low:
        return None, None
    every_n = _EVERY_N_RE.search(low)
    if every_n:
        raw_step = int(every_n.group(1))
        if raw_step < 1 or raw_step > 366:
            return None, None
        step = raw_step
        raw_unit = every_n.group(2).lower()
        if raw_unit.startswith("day"):
            return "day", step
        if raw_unit.startswith("week"):
            return "week", step
        if raw_unit.startswith("month"):
            return "month", step
        if raw_unit.startswith("year"):
            return "year", step
    if re.search(r"\b(semi[- ]?annual(?:ly)?|bi[- ]?annual(?:ly)?|half[- ]?year(?:ly)?)\b", low):
        return "month", 6
    if re.search(r"\bquarterly\b", low):
        return "month", 3
    if re.search(r"\bbi[- ]?weekly\b|\bfortnightly\b", low):
        return "week", 2
    if re.search(r"\b(?:yearly|annually|annual|per\s+year|every\s+year)\b", low):
        return "year", 1
    if re.search(r"\b(?:monthly|per\s+month|every\s+month)\b", low):
        return "month", 1
    if re.search(r"\b(?:weekly|per\s+week|every\s+week)\b", low):
        return "week", 1
    if re.search(r"\b(?:daily|per\s+day|every\s+day)\b", low):
        return "day", 1
    return None, None


def detect_recurring_from_text(
    text: str,
    *,
    anchor_date: date | None = None,
) -> dict[str, Any]:
    """Detect explicit recurring subscription metadata from invoice/receipt text.

    Intentionally conservative: ignores bare adjectives inside a ``Description:`` line
    (such as ``Description: Monthly hosting for studio website``) unless an explicit
    recurring header or billing/renewal clause is present.
    """
    empty: dict[str, Any] = {
        "is_recurring": False,
        "cadence_unit": None,
        "cadence_interval": None,
        "billing_day": None,
        "billing_month": None,
    }
    if not text or not text.strip():
        return empty

    raw_lines = text.splitlines()
    if any(_INJECTION_DIRECTIVE_LINE_RE.search(line) for line in raw_lines):
        # Refuse heuristic recurring auto-detection on texts containing prompt-injection directives.
        return empty

    recurring_header = _HEADER_RECURRING_RE.search(text)
    if recurring_header:
        val = recurring_header.group(1).strip().lower()
        if val in {"false", "no", "0", "none", "off"}:
            return empty

    cadence_header = _HEADER_CADENCE_RE.search(text)
    explicit_clause = _EXPLICIT_CLAUSE_RE.search(text)
    if not (recurring_header or cadence_header or explicit_clause):
        return empty

    unit: CadenceUnit | None = None
    interval: int | None = None
    billing_day: int | None = None
    billing_month: int | None = None

    for source in (
        cadence_header.group(1) if cadence_header else "",
        recurring_header.group(1) if recurring_header else "",
        text,
    ):
        if unit is None and source:
            unit, interval = _parse_cadence_phrase(source)

    day_header = _HEADER_BILLING_DAY_RE.search(text)
    if day_header:
        parsed_day = int(day_header.group(1))
        if 1 <= parsed_day <= 31:
            billing_day = parsed_day

    month_header = _HEADER_BILLING_MONTH_RE.search(text)
    if month_header:
        raw_month = month_header.group(1).strip().lower()
        if raw_month.isdigit():
            parsed_month = int(raw_month)
            if 1 <= parsed_month <= 12:
                billing_month = parsed_month
        else:
            billing_month = _MONTH_LOOKUP.get(raw_month)

    day_of_month_match = _EVERY_DAY_OF_MONTH_RE.search(text)
    month_day_match = _EVERY_MONTH_DAY_RE.search(text)
    if day_of_month_match:
        parsed_day = int(day_of_month_match.group(1))
        parsed_month = _MONTH_LOOKUP.get(day_of_month_match.group(2).lower())
        if parsed_month and 1 <= parsed_day <= 31:
            if billing_day is None:
                billing_day = parsed_day
            if billing_month is None:
                billing_month = parsed_month
            if unit is None:
                unit, interval = "year", 1
    elif month_day_match:
        parsed_month = _MONTH_LOOKUP.get(month_day_match.group(1).lower())
        parsed_day = int(month_day_match.group(2))
        if parsed_month and 1 <= parsed_day <= 31:
            if billing_day is None:
                billing_day = parsed_day
            if billing_month is None:
                billing_month = parsed_month
            if unit is None:
                unit, interval = "year", 1

    if billing_day is None:
        on_day_match = _ON_DAY_OF_MONTH_RE.search(text)
        if on_day_match:
            parsed_day = int(on_day_match.group(1))
            if 1 <= parsed_day <= 31:
                billing_day = parsed_day

    if unit is None:
        unit = "month"
    if interval is None:
        interval = 1

    if unit in ("month", "year") and billing_day is None and anchor_date is not None:
        billing_day = anchor_date.day
    if unit == "year" and billing_month is None and anchor_date is not None:
        billing_month = anchor_date.month
    if unit not in ("month", "year"):
        billing_day = None
    if unit != "year":
        billing_month = None

    return {
        "is_recurring": True,
        "cadence_unit": unit,
        "cadence_interval": interval,
        "billing_day": billing_day,
        "billing_month": billing_month,
    }
