"""Field cleaners, recurring schedule detection, and structured JSON parsing."""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from ledger.fx import RATES_TO_USD
from ledger.schemas import DraftValues

from .prompts import _has_injection_directive, _strip_injection_directives

Structured = TypeVar("Structured", bound=BaseModel)


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"Unsupported JSON constant: {token}")


def _arguments(value: object) -> dict | None:
    if isinstance(value, str):
        try:
            value = json.loads(value, parse_constant=_reject_json_constant)
        except ValueError:
            return None
    return value if isinstance(value, dict) else None


_EMPTY_TOKENS = frozenset({"", "null", "none", "n/a", "na", "unknown", "-"})
_CURRENCY_ALIASES = {
    "€": "EUR", "EURO": "EUR", "EUROS": "EUR",
    "$": "USD", "US$": "USD", "USD$": "USD", "DOLLAR": "USD", "DOLLARS": "USD",
    "£": "GBP", "POUND": "GBP", "POUNDS": "GBP",
    "₾": "GEL", "LARI": "GEL", "LARIS": "GEL",
    "¥": "JPY", "YEN": "JPY", "CHF": "CHF",
    "C$": "CAD", "CA$": "CAD", "A$": "AUD", "AU$": "AUD",
    "NZ$": "NZD", "HK$": "HKD", "S$": "SGD",
    "ZŁ": "PLN", "₺": "TRY", "₹": "INR", "₩": "KRW",
}
_CURRENCY_SYMBOL_ALIASES = sorted(
    (
        (symbol, code)
        for symbol, code in _CURRENCY_ALIASES.items()
        if not symbol.isascii() or not symbol.isalpha()
    ),
    key=lambda pair: len(pair[0]),
    reverse=True,
)
_DATE_FORMATS = (
    "%Y-%m-%d", "%Y/%m/%d", "%d.%m.%Y", "%d/%m/%Y", "%d-%m-%Y",
    "%B %d, %Y", "%b %d, %Y", "%d %B %Y", "%d %b %Y",
)

_SUPPORTED_CURRENCIES = frozenset(RATES_TO_USD)
_ISO_4217_CURRENCIES = _SUPPORTED_CURRENCIES


def _clean_str(value: object, max_len: int) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if cleaned.casefold() in _EMPTY_TOKENS:
        return None
    return cleaned[:max_len]


def _clean_currency(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if cleaned.casefold() in _EMPTY_TOKENS:
        return None
    upper = cleaned.upper()
    if upper in _SUPPORTED_CURRENCIES:
        return upper
    if upper in _CURRENCY_ALIASES and _CURRENCY_ALIASES[upper] in _SUPPORTED_CURRENCIES:
        return _CURRENCY_ALIASES[upper]
    for symbol, code in _CURRENCY_SYMBOL_ALIASES:
        if symbol in upper and code in _SUPPORTED_CURRENCIES:
            return code
    for token in re.findall(r"\b([A-Z]{3})\b", upper):
        if token in _SUPPORTED_CURRENCIES:
            return token
    for token in re.findall(r"[A-Z]+", upper):
        if token in _CURRENCY_ALIASES and _CURRENCY_ALIASES[token] in _SUPPORTED_CURRENCIES:
            return _CURRENCY_ALIASES[token]
    return None


def _clean_amount(value: object) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float, Decimal)):
        raw = str(value)
    elif isinstance(value, str):
        raw = value.strip()
        if raw.casefold() in _EMPTY_TOKENS:
            return None
    else:
        return None
    raw = re.sub(r"[^\d,.\-+]", "", raw)
    if not raw:
        return None
    if "," in raw and "." in raw:
        if raw.rfind(",") > raw.rfind("."):
            raw = raw.replace(".", "").replace(",", ".")
        else:
            raw = raw.replace(",", "")
    elif re.fullmatch(r"[+-]?\d+,\d{1,2}", raw):
        raw = raw.replace(",", ".")
    elif "," in raw:
        raw = raw.replace(",", "")
    try:
        parsed = abs(Decimal(raw))
    except InvalidOperation:
        return None
    if not parsed.is_finite() or parsed <= 0 or parsed >= Decimal("1000000000"):
        return None
    quantized = parsed.quantize(Decimal("0.01"))
    if quantized <= 0 or quantized >= Decimal("1000000000"):
        return None
    return quantized


def _clean_date(value: object) -> str | None:
    text = _clean_str(value, 40)
    if text is None:
        return None
    for fmt in _DATE_FORMATS:
        try:
            parsed = datetime.strptime(text, fmt).date()
        except ValueError:
            continue
        if 1900 <= parsed.year <= 9998:
            return parsed.isoformat()
    match = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", text)
    if match:
        try:
            parsed = date.fromisoformat(match.group(1))
        except ValueError:
            return None
        if 1900 <= parsed.year <= 9998:
            return parsed.isoformat()
    return None


_MONTH_NAME_MAP: dict[str, int] = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
_MONTH_ALT = "|".join(sorted(_MONTH_NAME_MAP, key=len, reverse=True))
_INTERVAL_WORDS: dict[str, int] = {
    "one": 1, "two": 2, "other": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
}
_CADENCE_WORD_MAP: dict[str, tuple[str, int]] = {
    "daily": ("day", 1), "day": ("day", 1), "days": ("day", 1),
    "weekly": ("week", 1), "week": ("week", 1), "weeks": ("week", 1),
    "biweekly": ("week", 2), "bi-weekly": ("week", 2), "fortnightly": ("week", 2),
    "monthly": ("month", 1), "month": ("month", 1), "months": ("month", 1),
    "bimonthly": ("month", 2), "bi-monthly": ("month", 2),
    "quarterly": ("month", 3), "quarter": ("month", 3), "quarters": ("month", 3),
    "semiannual": ("month", 6), "semi-annual": ("month", 6),
    "semiannually": ("month", 6), "semi-annually": ("month", 6),
    "biannual": ("month", 6), "bi-annual": ("month", 6),
    "biannually": ("month", 6), "bi-annually": ("month", 6),
    "yearly": ("year", 1), "annual": ("year", 1), "annually": ("year", 1),
    "year": ("year", 1), "years": ("year", 1),
}
_CADENCE_WORD_ALT = "|".join(
    re.escape(key)
    for key in sorted(
        (
            "daily", "weekly", "biweekly", "bi-weekly", "fortnightly",
            "monthly", "bimonthly", "bi-monthly", "quarterly",
            "semiannual", "semi-annual", "semiannually", "semi-annually",
            "biannual", "bi-annual", "biannually", "bi-annually",
            "yearly", "annual", "annually",
        ),
        key=len,
        reverse=True,
    )
)
_EVERY_DAY_OF_MONTH_RE = re.compile(
    rf"\bevery\s+(?:year\s+on\s+(?:the\s+)?)?(?P<day>[0-3]?\d)(?:st|nd|rd|th)?\s+"
    rf"(?:of\s+)?(?P<mon>{_MONTH_ALT})\b",
    re.IGNORECASE,
)
_EVERY_MONTH_DAY_RE = re.compile(
    rf"\bevery\s+(?:year\s+on\s+(?:the\s+)?)?(?P<mon>{_MONTH_ALT})\s+"
    r"(?P<day>[0-3]?\d)(?:st|nd|rd|th)?\b",
    re.IGNORECASE,
)
_EVERY_N_UNITS_RE = re.compile(
    r"\bevery\s+(?P<num>\d{1,3}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|other)\s+"
    r"(?P<unit>days?|weeks?|months?|years?|quarters?)\b",
    re.IGNORECASE,
)
_VERB_EVERY_N_UNITS_RE = re.compile(
    r"\b(?:billed|charged|renews?|auto[- ]?renews?|renewing|debited|invoiced|payable|recurring"
    r"|subscription|plan|membership)\s+(?:automatically\s+)?every\s+"
    r"(?P<num>\d{1,3}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|other)\s+"
    r"(?P<unit>days?|weeks?|months?|years?|quarters?)\b",
    re.IGNORECASE,
)
_EVERY_SINGLE_UNIT_RE = re.compile(
    r"\bevery\s+(?P<unit>day|week|month|year|quarter)\b",
    re.IGNORECASE,
)
_VERB_EVERY_SINGLE_UNIT_RE = re.compile(
    r"\b(?:billed|charged|renews?|auto[- ]?renews?|renewing|debited|invoiced|payable|recurring"
    r"|subscription|plan|membership)\s+(?:automatically\s+)?every\s+(?P<unit>day|week|month|year|quarter)\b",
    re.IGNORECASE,
)
_VERB_CADENCE_RE = re.compile(
    rf"\b(?:billed|charged|renews?|auto[- ]?renews?|renewing|debited|invoiced|payable|recurring)"
    rf"\s+(?:on\s+a\s+|automatically\s+)?(?P<word>{_CADENCE_WORD_ALT})\b",
    re.IGNORECASE,
)
_CADENCE_PLAN_RE = re.compile(
    rf"\b(?P<word>{_CADENCE_WORD_ALT})\s+"
    r"(?:auto[- ]?renew(?:al|s|ing)?|renews?|billing|subscription|plan|membership|renewal|recurring)\b",
    re.IGNORECASE,
)
_AUTO_RENEW_DAY_RE = re.compile(
    r"\b(?:auto[- ]?renews?|renews?|renewing|charged|billed|debited)"
    r"\s+(?:automatically\s+)?(?:monthly\s+|each\s+month\s+|every\s+month\s+)?"
    r"on\s+(?:the\s+)?(?:day\s+)?(?P<day>[0-3]?\d)(?:st|nd|rd|th)?(?:\s+of\s+(?:each|every)\s+month)?\b",
    re.IGNORECASE,
)
_AUTO_RENEW_MONTH_DAY_RE = re.compile(
    rf"\b(?:auto[- ]?renews?|renews?|renewing|charged|billed)"
    rf"\s+(?:automatically\s+)?(?:annually\s+|yearly\s+)?on\s+(?:the\s+)?"
    rf"(?:(?P<day1>[0-3]?\d)(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<mon1>{_MONTH_ALT})"
    rf"|(?P<mon2>{_MONTH_ALT})\s+(?P<day2>[0-3]?\d)(?:st|nd|rd|th)?)\b",
    re.IGNORECASE,
)
_AUTO_RENEW_STANDALONE_RE = re.compile(
    r"(?<!no\s)(?<!not\s)(?<!without\s)\bauto[- ]?renew(?:s|al|ing)?\b",
    re.IGNORECASE,
)
_AUTO_RENEW_DISABLED_RE = re.compile(
    r"\b(?:no\s+auto[- ]?renew|auto[- ]?renew(?:al|s)?(?:\s*[:=]\s*|\s+is\s+|\s+)(?:off|disabled|false|no))\b",
    re.IGNORECASE,
)
_RECURRING_PHRASE_RE = re.compile(
    r"\brecurring\s+(?:subscription|charge|payment|bill|invoice|plan|membership|billing)\b",
    re.IGNORECASE,
)
_ON_DAY_MODIFIER_RE = re.compile(
    r"\b(?:on\s+(?:the\s+)?(?P<day1>[0-3]?\d)(?:st|nd|rd|th)|billing\s+day(?:\s*[:=]\s*|\s+)(?P<day2>[0-3]?\d)"
    r"|on\s+day\s+(?P<day3>[0-3]?\d))\b",
    re.IGNORECASE,
)
_HEADER_LINE_RE = re.compile(
    r"(?m)^[ \t]*(?:[-•][ \t]*)?([a-zA-Z][a-zA-Z _-]{1,25})[ \t]*:[ \t]*([^\r\n]+)"
)


def _parse_interval_num(raw: str) -> int:
    lowered = raw.lower()
    num = _INTERVAL_WORDS.get(lowered)
    return int(lowered) if num is None else num


def _match_yearly_month_day(text: str) -> tuple[int, int] | None:
    if m := _EVERY_DAY_OF_MONTH_RE.search(text):
        day, mon = int(m.group("day")), _MONTH_NAME_MAP.get(m.group("mon").lower())
        if 1 <= day <= 31 and mon:
            return day, mon
    if m := _EVERY_MONTH_DAY_RE.search(text):
        day, mon = int(m.group("day")), _MONTH_NAME_MAP.get(m.group("mon").lower())
        if 1 <= day <= 31 and mon:
            return day, mon
    if m := _AUTO_RENEW_MONTH_DAY_RE.search(text):
        raw_day = m.group("day1") or m.group("day2")
        raw_mon = m.group("mon1") or m.group("mon2")
        day = int(raw_day) if raw_day else 0
        mon = _MONTH_NAME_MAP.get((raw_mon or "").lower())
        if 1 <= day <= 31 and mon:
            return day, mon
    return None


def _clean_int_range(value: object, *, low: int, high: int) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value if low <= value <= high else None
    if isinstance(value, str):
        stripped = value.strip().casefold()
        if stripped in _EMPTY_TOKENS:
            return None
        if high == 12 and stripped in _MONTH_NAME_MAP:
            return _MONTH_NAME_MAP[stripped]
        if stripped in _INTERVAL_WORDS:
            num = _INTERVAL_WORDS[stripped]
            return num if low <= num <= high else None
        match = re.search(r"\d+", stripped)
        if match:
            num = int(match.group())
            return num if low <= num <= high else None
    return None


def _clean_cadence_unit_interval(
    raw_unit: object, raw_interval: object
) -> tuple[str | None, int | None]:
    interval = _clean_int_range(raw_interval, low=1, high=366)
    unit_str = (_clean_str(raw_unit, 32) or "").casefold()
    if not unit_str:
        return None, interval
    if unit_str in _CADENCE_WORD_MAP:
        mapped_unit, mapped_interval = _CADENCE_WORD_MAP[unit_str]
        if interval is None:
            interval = mapped_interval
        elif mapped_interval > 1 and unit_str in {"quarter", "quarters"}:
            total = interval * mapped_interval
            if total > 366:
                return None, None
            interval = total
        return mapped_unit, interval
    if m := _EVERY_N_UNITS_RE.search(unit_str):
        num = _parse_interval_num(m.group("num"))
        mapped_unit, mult = _CADENCE_WORD_MAP[m.group("unit").lower()]
        total = num * mult
        if num < 1 or total < 1 or total > 366:
            return None, interval
        return mapped_unit, total
    return None, interval


def _parse_cadence_expression(text: str) -> tuple[str | None, int | None, int | None, int | None]:
    """Parse a cadence/schedule string into (unit, interval, billing_day, billing_month)."""
    if yearly := _match_yearly_month_day(text):
        return "year", 1, yearly[0], yearly[1]

    unit: str | None = None
    interval: int | None = None
    billing_day: int | None = None
    billing_month: int | None = None

    if m := _EVERY_N_UNITS_RE.search(text):
        num = _parse_interval_num(m.group("num"))
        mapped_unit, mult = _CADENCE_WORD_MAP[m.group("unit").lower()]
        total = num * mult
        if 1 <= num and 1 <= total <= 366:
            unit, interval = mapped_unit, total
    elif m := _EVERY_SINGLE_UNIT_RE.search(text):
        unit, interval = _CADENCE_WORD_MAP[m.group("unit").lower()]
    elif m := _VERB_CADENCE_RE.search(text):
        unit, interval = _CADENCE_WORD_MAP[m.group("word").lower()]
    elif m := _CADENCE_PLAN_RE.search(text):
        unit, interval = _CADENCE_WORD_MAP[m.group("word").lower()]
    else:
        for word in re.findall(r"[a-z-]+", text.lower()):
            if word in _CADENCE_WORD_MAP and word not in {
                "day", "days", "week", "weeks", "month", "months", "year", "years"
            }:
                unit, interval = _CADENCE_WORD_MAP[word]
                break

    if m := _AUTO_RENEW_DAY_RE.search(text):
        day = int(m.group("day"))
        if 1 <= day <= 31:
            billing_day = day
            if unit is None:
                unit, interval = "month", 1
    elif m := _ON_DAY_MODIFIER_RE.search(text):
        raw_day = m.group("day1") or m.group("day2") or m.group("day3")
        day = int(raw_day) if raw_day else 0
        if 1 <= day <= 31:
            billing_day = day

    return unit, interval, billing_day, billing_month


def detect_recurring_metadata(
    text: str,
    *,
    reference_date: date | None = None,
    require_structured_cadence: bool = False,
) -> dict[str, Any]:
    """Deterministically detect recurring subscription metadata from invoice/receipt text."""
    empty: dict[str, Any] = {
        "is_recurring": False,
        "cadence_unit": None,
        "cadence_interval": None,
        "billing_day": None,
        "billing_month": None,
    }
    if not text or not text.strip():
        return empty

    # Disable heuristic recurring detection across documents with injection directives
    # or XML delimiter breakouts so multi-line injections cannot coerce recurring schedules.
    if _has_injection_directive(text):
        return empty

    text = _strip_injection_directives(text)
    if not text.strip():
        return empty

    headers: dict[str, str] = {}
    for match in _HEADER_LINE_RE.finditer(text):
        key = " ".join(re.split(r"[ _-]+", match.group(1).lower().strip()))
        headers[key] = match.group(2).strip()

    explicit_recurring = headers.get("recurring", "").strip().casefold()
    if explicit_recurring in {"false", "no", "0", "none", "off"}:
        return empty

    is_recurring = explicit_recurring in {"true", "yes", "1", "on"}
    unit: str | None = None
    interval: int | None = None
    billing_day = _clean_int_range(headers.get("billing day"), low=1, high=31)
    billing_month = _clean_int_range(headers.get("billing month"), low=1, high=12)

    cadence_header = (
        headers.get("cadence")
        or headers.get("billing cycle")
        or headers.get("billing frequency")
        or headers.get("frequency")
        or headers.get("renewal")
    )
    if cadence_header:
        if m_zero := _EVERY_N_UNITS_RE.search(cadence_header):
            parsed_num = _parse_interval_num(m_zero.group("num"))
            _, mult = _CADENCE_WORD_MAP[m_zero.group("unit").lower()]
            if parsed_num < 1 or parsed_num * mult > 366:
                return empty
        h_unit, h_interval, h_day, h_month = _parse_cadence_expression(cadence_header)
        if h_unit is None:
            h_unit, h_interval = _clean_cadence_unit_interval(
                cadence_header, headers.get("interval") or headers.get("cadence interval")
            )
        if h_unit is not None:
            is_recurring = True
            unit = h_unit
            interval = h_interval or 1
        if billing_day is None and h_day is not None:
            billing_day = h_day
        if billing_month is None and h_month is not None:
            billing_month = h_month

    if headers.get("cadence unit"):
        u2, i2 = _clean_cadence_unit_interval(
            headers.get("cadence unit"),
            headers.get("cadence interval") or headers.get("interval"),
        )
        if u2 is not None:
            is_recurring = True
            unit = u2
            interval = i2 or interval or 1

    if headers.get("cadence interval") or headers.get("interval"):
        parsed_int = _clean_int_range(
            headers.get("cadence interval") or headers.get("interval"), low=1, high=366
        )
        if parsed_int is not None:
            interval = parsed_int

    # Check explicit natural-language recurring clauses in document body
    body_unit: str | None = None
    body_interval: int | None = None
    body_day: int | None = None
    body_month: int | None = None
    has_explicit_clause = False

    if yearly := _match_yearly_month_day(text):
        has_explicit_clause = True
        body_unit, body_interval, body_day, body_month = "year", 1, yearly[0], yearly[1]
    elif m := _VERB_EVERY_N_UNITS_RE.search(text):
        num = _parse_interval_num(m.group("num"))
        mapped_unit, mult = _CADENCE_WORD_MAP[m.group("unit").lower()]
        total = num * mult
        if 1 <= num and 1 <= total <= 366 and not (require_structured_cadence and mapped_unit == "day"):
            has_explicit_clause = True
            body_unit, body_interval = mapped_unit, total
    elif m := _VERB_EVERY_SINGLE_UNIT_RE.search(text):
        mapped_unit, mapped_interval = _CADENCE_WORD_MAP[m.group("unit").lower()]
        if not (require_structured_cadence and mapped_unit == "day"):
            has_explicit_clause = True
            body_unit, body_interval = mapped_unit, mapped_interval
    elif m := _VERB_CADENCE_RE.search(text):
        mapped_unit, mapped_interval = _CADENCE_WORD_MAP[m.group("word").lower()]
        if not (require_structured_cadence and mapped_unit == "day"):
            has_explicit_clause = True
            body_unit, body_interval = mapped_unit, mapped_interval
    elif m := _CADENCE_PLAN_RE.search(text):
        mapped_unit, mapped_interval = _CADENCE_WORD_MAP[m.group("word").lower()]
        if not (require_structured_cadence and mapped_unit == "day"):
            has_explicit_clause = True
            body_unit, body_interval = mapped_unit, mapped_interval
    elif m := _AUTO_RENEW_DAY_RE.search(text):
        day = int(m.group("day"))
        if 1 <= day <= 31:
            has_explicit_clause = True
            body_unit, body_interval, body_day = "month", 1, day
    elif not require_structured_cadence and (
        _RECURRING_PHRASE_RE.search(text)
        or (_AUTO_RENEW_STANDALONE_RE.search(text) and not _AUTO_RENEW_DISABLED_RE.search(text))
    ):
        has_explicit_clause = True
        body_unit, body_interval, body_day, body_month = _parse_cadence_expression(text)
        if body_unit is None:
            body_unit, body_interval = "month", 1

    if has_explicit_clause:
        is_recurring = True
        if unit is None and body_unit is not None:
            unit = body_unit
            interval = interval or body_interval or 1
        if billing_day is None and body_day is not None:
            billing_day = body_day
        if billing_month is None and body_month is not None:
            billing_month = body_month

    if not is_recurring:
        return empty

    unit = unit or "month"
    interval = interval or 1

    # Never auto-enable high-frequency daily recurring fallback when the LLM did not mark recurring
    if require_structured_cadence and unit == "day":
        return empty

    # Extract trailing "on the Nth" / "on day N" modifier when recurring
    if billing_day is None and unit in {"month", "year"}:
        if m := _AUTO_RENEW_DAY_RE.search(text):
            day = int(m.group("day"))
            if 1 <= day <= 31:
                billing_day = day
        elif m := _ON_DAY_MODIFIER_RE.search(text):
            raw_day = m.group("day1") or m.group("day2") or m.group("day3")
            day = int(raw_day) if raw_day else 0
            if 1 <= day <= 31:
                billing_day = day

    if unit in {"day", "week"}:
        billing_day = None
        billing_month = None
    elif unit == "month":
        billing_month = None
        if billing_day is None and reference_date is not None:
            billing_day = reference_date.day
    elif unit == "year":
        if billing_day is None and reference_date is not None:
            billing_day = reference_date.day
        if billing_month is None and reference_date is not None:
            billing_month = reference_date.month

    return {
        "is_recurring": True,
        "cadence_unit": unit,
        "cadence_interval": interval,
        "billing_day": billing_day,
        "billing_month": billing_month,
    }


def _enrich_draft_with_recurring_hints(draft: DraftValues, text: str) -> DraftValues:
    """Fill recurring fields from unambiguous receipt clues when the model missed them."""
    if "is_recurring" not in DraftValues.model_fields:
        return draft
    ref_date = draft.paid_on or draft.issued_on
    llm_marked_recurring = bool(getattr(draft, "is_recurring", False))
    detected = detect_recurring_metadata(
        text,
        reference_date=ref_date,
        require_structured_cadence=not llm_marked_recurring,
    )
    if llm_marked_recurring:
        unit = getattr(draft, "cadence_unit", None) or detected["cadence_unit"] or "month"
        interval = getattr(draft, "cadence_interval", None) or detected["cadence_interval"] or 1
        billing_day = getattr(draft, "billing_day", None)
        billing_month = getattr(draft, "billing_month", None)
        if unit in {"day", "week"}:
            billing_day = None
            billing_month = None
        else:
            if billing_day is None:
                billing_day = detected["billing_day"] or (ref_date.day if ref_date else None)
            if unit == "year":
                if billing_month is None:
                    billing_month = detected["billing_month"] or (
                        ref_date.month if ref_date else None
                    )
            else:
                billing_month = None
        return draft.model_copy(
            update={
                "cadence_unit": unit,
                "cadence_interval": interval,
                "billing_day": billing_day,
                "billing_month": billing_month,
            }
        )
    if not detected["is_recurring"]:
        return draft
    return draft.model_copy(update=detected)


def _sanitize_draft_payload(data: dict[str, Any]) -> dict[str, Any]:
    raw_dir = (_clean_str(data.get("direction"), 32) or "").casefold()
    if raw_dir in {"expense", "outflow", "debit", "cost", "bill"}:
        direction = "expense"
    elif raw_dir in {"income", "inflow", "credit", "revenue"}:
        direction = "income"
    else:
        direction = None

    raw_status = (_clean_str(data.get("status"), 32) or "").casefold()
    if raw_status in {"paid", "settled", "completed"}:
        status = "paid"
    elif raw_status in {"open", "unpaid", "due", "pending", "overdue", "outstanding"}:
        status = "open"
    else:
        status = None

    paid_on = _clean_date(data.get("paid_on"))
    if status == "open":
        paid_on = None
    elif status is None and paid_on is not None:
        status = "paid"

    sanitized: dict[str, Any] = {
        "direction": direction,
        "status": status,
        "counterparty": _clean_str(data.get("counterparty"), 160),
        "reference": _clean_str(data.get("reference"), 160),
        "description": _clean_str(data.get("description"), 1000),
        "category": _clean_str(data.get("category"), 160),
        "amount": _clean_amount(data.get("amount")),
        "currency": _clean_currency(data.get("currency")),
        "issued_on": _clean_date(data.get("issued_on")),
        "paid_on": paid_on,
        "evidence": _clean_str(data.get("evidence"), 1000),
    }

    if "is_recurring" in DraftValues.model_fields:
        raw_rec = data.get("is_recurring")
        if isinstance(raw_rec, bool):
            is_recurring = raw_rec
        elif isinstance(raw_rec, str):
            is_recurring = raw_rec.strip().casefold() in {"true", "yes", "1"}
        else:
            is_recurring = False

        cadence_unit, cadence_interval = _clean_cadence_unit_interval(
            data.get("cadence_unit"), data.get("cadence_interval")
        )
        billing_day = _clean_int_range(data.get("billing_day"), low=1, high=31)
        billing_month = _clean_int_range(data.get("billing_month"), low=1, high=12)
        if not is_recurring and cadence_unit is not None:
            is_recurring = True
        if not is_recurring:
            cadence_unit = None
            cadence_interval = None
            billing_day = None
            billing_month = None
        else:
            cadence_unit = cadence_unit or "month"
            cadence_interval = cadence_interval or 1
            if cadence_unit in {"day", "week"}:
                billing_day = None
                billing_month = None
            elif cadence_unit == "month":
                billing_month = None

        sanitized.update(
            {
                "is_recurring": is_recurring,
                "cadence_unit": cadence_unit,
                "cadence_interval": cadence_interval,
                "billing_day": billing_day,
                "billing_month": billing_month,
            }
        )

    return sanitized


def _sanitize_narrative_payload(data: dict[str, Any]) -> dict[str, Any]:
    raw_answer = data.get("answer")
    answer = raw_answer.strip()[:4000] if isinstance(raw_answer, str) else raw_answer
    raw_citations = data.get("citations")
    citations: list[int] = []
    if isinstance(raw_citations, list):
        citations = list(
            dict.fromkeys(item for item in raw_citations if type(item) is int)
        )[:5]
    return {"answer": answer, "citations": citations}


def _strip_think_blocks(content: str) -> str:
    """Remove <think>...</think> reasoning blocks in linear O(N) time."""
    if "<think>" not in content:
        return content
    parts: list[str] = []
    cursor = 0
    while True:
        start = content.find("<think>", cursor)
        if start == -1:
            parts.append(content[cursor:])
            break
        end = content.find("</think>", start + 7)
        if end == -1:
            parts.append(content[cursor:])
            break
        parts.append(content[cursor:start])
        cursor = end + 8
    return "".join(parts)


def _strip_json_wrappers(content: str) -> str:
    cleaned = _strip_think_blocks(content).strip()
    if cleaned.startswith("```") and cleaned.endswith("```") and len(cleaned) >= 6:
        inner = cleaned[3:-3]
        if inner[:4].lower() == "json" and (len(inner) == 4 or inner[4].isspace()):
            inner = inner[4:]
        cleaned = inner.strip()
    return cleaned


def _enforce_supported_draft_currency(draft: DraftValues) -> DraftValues:
    if draft.currency is not None and draft.currency.strip().upper() not in _SUPPORTED_CURRENCIES:
        return draft.model_copy(update={"currency": None})
    return draft


def _parse_structured(schema: type[Structured], content: str) -> Structured:
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Empty structured content")
    cleaned = _strip_json_wrappers(content)
    try:
        parsed = schema.model_validate_json(cleaned)
        if schema is DraftValues and isinstance(parsed, DraftValues):
            return _enforce_supported_draft_currency(parsed)  # type: ignore[return-value]
        return parsed
    except ValidationError as exc:
        try:
            data = json.loads(cleaned, parse_constant=_reject_json_constant)
        except ValueError:
            start = cleaned.find("{")
            end = cleaned.rfind("}")
            if start != -1 and end > start:
                try:
                    data = json.loads(
                        cleaned[start : end + 1], parse_constant=_reject_json_constant
                    )
                except ValueError:
                    raise exc from None
            else:
                raise exc from None
        if not isinstance(data, dict):
            raise exc from None
        if schema is DraftValues:
            return schema.model_validate(_sanitize_draft_payload(data))
        from .base import Narrative

        if schema is Narrative:
            return schema.model_validate(_sanitize_narrative_payload(data))
        raise exc from None
