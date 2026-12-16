"""Deterministic recurring-subscription detection for uploaded invoices and receipts."""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from ledger.schemas import DraftValues

from .fields import _EMPTY_TOKENS, _clean_str
from .prompts import _has_injection_directive, _strip_injection_directives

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
_UNIT_WORDS = frozenset({"day", "days", "week", "weeks", "month", "months", "year", "years"})
_CADENCE_WORD_ALT = "|".join(
    re.escape(word)
    for word in sorted(
        (word for word in _CADENCE_WORD_MAP if word not in _UNIT_WORDS | {"quarter", "quarters"}),
        key=len,
        reverse=True,
    )
)
_NUM_ALT = r"\d{1,3}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|other"
_UNIT_ALT = r"days?|weeks?|months?|years?|quarters?"
_BILLING_VERB_ALT = (
    r"billed|charged|renews?|auto[- ]?renews?|renewing|debited|invoiced|payable|recurring"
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
    rf"\bevery\s+(?P<num>{_NUM_ALT})\s+(?P<unit>{_UNIT_ALT})\b", re.IGNORECASE
)
_VERB_EVERY_N_UNITS_RE = re.compile(
    rf"\b(?:{_BILLING_VERB_ALT}|subscription|plan|membership)\s+(?:automatically\s+)?every\s+"
    rf"(?P<num>{_NUM_ALT})\s+(?P<unit>{_UNIT_ALT})\b",
    re.IGNORECASE,
)
_EVERY_SINGLE_UNIT_RE = re.compile(
    r"\bevery\s+(?P<unit>day|week|month|year|quarter)\b",
    re.IGNORECASE,
)
_VERB_EVERY_SINGLE_UNIT_RE = re.compile(
    rf"\b(?:{_BILLING_VERB_ALT}|subscription|plan|membership)\s+(?:automatically\s+)?every\s+"
    r"(?P<unit>day|week|month|year|quarter)\b",
    re.IGNORECASE,
)
_VERB_CADENCE_RE = re.compile(
    rf"\b(?:{_BILLING_VERB_ALT})\s+(?:on\s+a\s+|automatically\s+)?(?P<word>{_CADENCE_WORD_ALT})\b",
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
_NOT_RECURRING: dict[str, Any] = {
    "is_recurring": False,
    "cadence_unit": None,
    "cadence_interval": None,
    "billing_day": None,
    "billing_month": None,
}

Cadence = tuple[str | None, int | None, int | None, int | None]


def _parse_interval_num(raw: str) -> int:
    lowered = raw.lower()
    num = _INTERVAL_WORDS.get(lowered)
    return int(lowered) if num is None else num


def _every_n(match: re.Match[str]) -> tuple[str, int] | None:
    """Turn an "every N units" match into (unit, interval), or None outside 1..366."""
    num = _parse_interval_num(match.group("num"))
    unit, multiplier = _CADENCE_WORD_MAP[match.group("unit").lower()]
    total = num * multiplier
    return (unit, total) if num >= 1 and 1 <= total <= 366 else None


def _valid_day(raw: str | None) -> int | None:
    day = int(raw) if raw else 0
    return day if 1 <= day <= 31 else None


def _billing_day_clause(text: str) -> tuple[int | None, bool]:
    """Return the billing day a renewal or "on the Nth" clause states, and whether it was a
    renewal clause (which also implies a monthly cadence)."""
    if m := _AUTO_RENEW_DAY_RE.search(text):
        return _valid_day(m.group("day")), True
    if m := _ON_DAY_MODIFIER_RE.search(text):
        return _valid_day(m.group("day1") or m.group("day2") or m.group("day3")), False
    return None, False


def _match_yearly_month_day(text: str) -> tuple[int, int] | None:
    for pattern in (_EVERY_DAY_OF_MONTH_RE, _EVERY_MONTH_DAY_RE, _AUTO_RENEW_MONTH_DAY_RE):
        if m := pattern.search(text):
            groups = m.groupdict()
            day = _valid_day(groups.get("day") or groups.get("day1") or groups.get("day2"))
            raw_month = groups.get("mon") or groups.get("mon1") or groups.get("mon2") or ""
            month = _MONTH_NAME_MAP.get(raw_month.lower())
            if day and month:
                return day, month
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
        return _every_n(m) or (None, interval)
    return None, interval


def _parse_cadence_expression(text: str) -> Cadence:
    """Parse a cadence/schedule string into (unit, interval, billing_day, billing_month)."""
    if yearly := _match_yearly_month_day(text):
        return "year", 1, *yearly

    cadence: tuple[str, int] | None = None
    if m := _EVERY_N_UNITS_RE.search(text):
        cadence = _every_n(m)
    elif m := _EVERY_SINGLE_UNIT_RE.search(text):
        cadence = _CADENCE_WORD_MAP[m.group("unit").lower()]
    elif m := _VERB_CADENCE_RE.search(text) or _CADENCE_PLAN_RE.search(text):
        cadence = _CADENCE_WORD_MAP[m.group("word").lower()]
    else:
        cadence = next(
            (
                _CADENCE_WORD_MAP[word]
                for word in re.findall(r"[a-z-]+", text.lower())
                if word in _CADENCE_WORD_MAP and word not in _UNIT_WORDS
            ),
            None,
        )
    unit, interval = cadence or (None, None)

    billing_day, renews = _billing_day_clause(text)
    if billing_day is not None and renews and unit is None:
        unit, interval = "month", 1
    return unit, interval, billing_day, None


def _body_cadence(text: str, require_structured_cadence: bool) -> Cadence | None:
    """Return the schedule an explicit billing clause in the document body states, if any.

    With ``require_structured_cadence`` (the model said the document is not recurring) only
    unambiguous clauses count, never a daily cadence or a bare "auto-renew" mention.
    """
    if yearly := _match_yearly_month_day(text):
        return "year", 1, *yearly
    if m := _VERB_EVERY_N_UNITS_RE.search(text):
        cadence = _every_n(m)
    elif m := _VERB_EVERY_SINGLE_UNIT_RE.search(text):
        cadence = _CADENCE_WORD_MAP[m.group("unit").lower()]
    elif m := _VERB_CADENCE_RE.search(text) or _CADENCE_PLAN_RE.search(text):
        cadence = _CADENCE_WORD_MAP[m.group("word").lower()]
    elif m := _AUTO_RENEW_DAY_RE.search(text):
        day = _valid_day(m.group("day"))
        return ("month", 1, day, None) if day else None
    elif not require_structured_cadence and (
        _RECURRING_PHRASE_RE.search(text)
        or (_AUTO_RENEW_STANDALONE_RE.search(text) and not _AUTO_RENEW_DISABLED_RE.search(text))
    ):
        unit, interval, day, month = _parse_cadence_expression(text)
        return (unit, interval, day, month) if unit else ("month", 1, day, month)
    else:
        return None
    if cadence is None or (require_structured_cadence and cadence[0] == "day"):
        return None
    return *cadence, None, None


def _schedule_fields(
    unit: str,
    interval: int,
    billing_day: int | None,
    billing_month: int | None,
    reference_date: date | None,
) -> dict[str, Any]:
    """Return recurring fields with the billing day and month that ``unit`` allows, filling
    them from ``reference_date`` when the document gives none."""
    if unit in {"day", "week"}:
        billing_day = billing_month = None
    else:
        if billing_day is None and reference_date is not None:
            billing_day = reference_date.day
        if unit != "year":
            billing_month = None
        elif billing_month is None and reference_date is not None:
            billing_month = reference_date.month
    return {
        "is_recurring": True,
        "cadence_unit": unit,
        "cadence_interval": interval,
        "billing_day": billing_day,
        "billing_month": billing_month,
    }


def detect_recurring_metadata(
    text: str,
    *,
    reference_date: date | None = None,
    require_structured_cadence: bool = False,
) -> dict[str, Any]:
    """Deterministically detect recurring subscription metadata from invoice/receipt text."""
    empty = dict(_NOT_RECURRING)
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
    interval_header = headers.get("cadence interval") or headers.get("interval")

    cadence_header = (
        headers.get("cadence")
        or headers.get("billing cycle")
        or headers.get("billing frequency")
        or headers.get("frequency")
        or headers.get("renewal")
    )
    if cadence_header:
        if (m := _EVERY_N_UNITS_RE.search(cadence_header)) and _every_n(m) is None:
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
        billing_day = billing_day if billing_day is not None else h_day
        billing_month = billing_month if billing_month is not None else h_month

    if headers.get("cadence unit"):
        header_unit, header_interval = _clean_cadence_unit_interval(
            headers.get("cadence unit"), interval_header
        )
        if header_unit is not None:
            is_recurring = True
            unit = header_unit
            interval = header_interval or interval or 1

    if interval_header:
        parsed_interval = _clean_int_range(interval_header, low=1, high=366)
        if parsed_interval is not None:
            interval = parsed_interval

    if body := _body_cadence(text, require_structured_cadence):
        body_unit, body_interval, body_day, body_month = body
        is_recurring = True
        if unit is None and body_unit is not None:
            unit = body_unit
            interval = interval or body_interval or 1
        billing_day = billing_day if billing_day is not None else body_day
        billing_month = billing_month if billing_month is not None else body_month

    if not is_recurring:
        return empty

    unit = unit or "month"
    interval = interval or 1

    # Never auto-enable high-frequency daily recurring fallback when the LLM did not mark recurring
    if require_structured_cadence and unit == "day":
        return empty

    if billing_day is None and unit in {"month", "year"}:
        billing_day = _billing_day_clause(text)[0]

    return _schedule_fields(unit, interval, billing_day, billing_month, reference_date)


def _enrich_draft_with_recurring_hints(draft: DraftValues, text: str) -> DraftValues:
    """Fill recurring fields from unambiguous receipt clues when the model missed them."""
    ref_date = draft.paid_on or draft.issued_on
    detected = detect_recurring_metadata(
        text,
        reference_date=ref_date,
        require_structured_cadence=not draft.is_recurring,
    )
    if draft.is_recurring:
        unit = draft.cadence_unit or detected["cadence_unit"] or "month"
        schedule = _schedule_fields(
            unit,
            draft.cadence_interval or detected["cadence_interval"] or 1,
            draft.billing_day if draft.billing_day is not None else detected["billing_day"],
            draft.billing_month if draft.billing_month is not None else detected["billing_month"],
            ref_date,
        )
        schedule.pop("is_recurring")
        return draft.model_copy(update=schedule)
    if not detected["is_recurring"]:
        return draft
    return draft.model_copy(update=detected)


def _sanitize_recurring_fields(data: dict[str, Any]) -> dict[str, Any]:
    """Coerce a model's loosely typed recurring fields into a consistent schedule."""
    raw = data.get("is_recurring")
    if isinstance(raw, bool):
        is_recurring = raw
    elif isinstance(raw, str):
        is_recurring = raw.strip().casefold() in {"true", "yes", "1"}
    else:
        is_recurring = False

    unit, interval = _clean_cadence_unit_interval(
        data.get("cadence_unit"), data.get("cadence_interval")
    )
    if not is_recurring and unit is None:
        return dict(_NOT_RECURRING)
    return _schedule_fields(
        unit or "month",
        interval or 1,
        _clean_int_range(data.get("billing_day"), low=1, high=31),
        _clean_int_range(data.get("billing_month"), low=1, high=12),
        None,
    )
