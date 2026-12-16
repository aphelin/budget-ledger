"""Deterministic natural-language parsers for money, dates, cadence, and commands."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from ledger.actions.schemas import (
    _CADENCE_NORMALIZE_MAP,
    _ISO_CURRENCIES,
    _ISO_CURRENCY_ALT,
    _KNOWN_UNSUPPORTED_CURRENCIES,
    _MONTH_LOOKUP,
    _MONTH_TOKEN_ALT,
    _NON_CURRENCY_UPPER_WORDS,
    _NUMBER_WORD_MAP,
)
from ledger.categorize import infer_category
from ledger.providers.fields import CURRENCY_SYMBOL_PATTERN, _clean_currency
from ledger.schemas import CadenceUnit, ledger_today

MAX_MONEY_AMOUNT = Decimal("1000000000")

# Currency detection patterns
_UPPER_CURRENCY_AFTER_RE = re.compile(r"\b\d[\d,]*(?:\.\d{1,2})?\s*([A-Z]{3})\b")
_UPPER_CURRENCY_BEFORE_RE = re.compile(r"\b([A-Z]{3})\s+\d[\d,]*(?:\.\d{1,2})?\b")
_KNOWN_UNSUPPORTED_AFTER_RE = re.compile(
    rf"\b\d[\d,]*(?:\.\d{{1,2}})?\s*({'|'.join(sorted(_KNOWN_UNSUPPORTED_CURRENCIES))})\b",
    re.IGNORECASE,
)
_KNOWN_UNSUPPORTED_BEFORE_RE = re.compile(
    rf"\b({'|'.join(sorted(_KNOWN_UNSUPPORTED_CURRENCIES))})\s+\d[\d,]*(?:\.\d{{1,2}})?\b",
    re.IGNORECASE,
)

# Date patterns
_ISO_DATE_RE = re.compile(r"\b(\d{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01]))\b")
_DMY_DATE_RE = re.compile(
    r"(?<!\d)(?P<day>[0-3]?\d)[/.](?P<mon>[0-1]?\d)[/.](?P<year>(?:19|20)\d{2})(?!\d)"
)
_DAY_MONTH_DATE_RE = re.compile(
    rf"(?<!\d)(?P<day>[0-3]?\d)(?:st|nd|rd|th)?[\s\-]*(?P<mon>{_MONTH_TOKEN_ALT})\b"
    r"(?:[\s,\-]+(?P<year>(?:19|20)\d{2})\b)?",
    re.IGNORECASE,
)
_MONTH_DAY_DATE_RE = re.compile(
    rf"\b(?P<mon>{_MONTH_TOKEN_ALT})[\s\-]*(?P<day>[0-3]?\d)(?:st|nd|rd|th)?\b"
    r"(?:[\s,\-]+(?P<year>(?:19|20)\d{2})\b)?",
    re.IGNORECASE,
)
_FLEX_DATE_FRAGMENT = (
    rf"(?:today|yesterday|\d{{4}}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])"
    rf"|[0-3]?\d[/.][0-1]?\d[/.](?:19|20)\d{{2}}"
    rf"|[0-3]?\d(?:st|nd|rd|th)?[\s\-]*(?:{_MONTH_TOKEN_ALT})(?:[\s,\-]+(?:19|20)\d{{2}})?"
    rf"|(?:{_MONTH_TOKEN_ALT})[\s\-]*[0-3]?\d(?:st|nd|rd|th)?(?:[\s,\-]+(?:19|20)\d{{2}})?)"
)
_DATE_CLAUSE_RE = re.compile(
    rf"\b(?:on|at|dated)\s+{_FLEX_DATE_FRAGMENT}\b",
    re.IGNORECASE,
)

_READ_QUESTION_START_RE = re.compile(
    r"^\s*(?:did|have|has|had|is|are|was|were|what|which|who|where|when|why|how"
    r"|any|show|list|tell|find|search|check|explain|summarize|compare|break\s+down)\b",
    re.IGNORECASE,
)

# Entry deterministic command patterns
_MARK_PAID_RE = re.compile(
    r"^\s*(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:(?:mark|set)\s+(?P<target1>.+?)\s+(?:as\s+)?(?:paid|settled)"
    r"|(?:pay|settle)\s+(?P<target2>.+?))"
    rf"(?:\s+(?:on|for)\s+(?P<date_clause>{_FLEX_DATE_FRAGMENT}))?"
    r"(?:\s+(?:today|yesterday))?"
    r"[\s.!]*$",
    re.IGNORECASE,
)
_MARK_OPEN_RE = re.compile(
    r"^\s*(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:(?:mark|set)\s+(?P<target1>.+?)\s+(?:as\s+)?(?:unpaid|open|pending)"
    r"|(?:reopen|unpay)\s+(?P<target2>.+?))"
    r"[\s.!]*$",
    re.IGNORECASE,
)
_DELETE_ENTRY_RE = re.compile(
    r"^\s*(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:delete|remove)\s+(?:the\s+)?(?P<target>.+?)"
    r"(?:\s+(?:entry|transaction|bill|invoice|receipt|expense|income))?"
    r"[\s.!]*$",
    re.IGNORECASE,
)
_UPDATE_CATEGORY_RE = re.compile(
    r"^\s*(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:(?:change|update|set)\s+(?P<target1>.+?)(?:'s)?\s+category\s+to\s+(?P<cat1>[A-Za-z][A-Za-z0-9 &/_-]{1,40})"
    r"|(?:recategorize|categorize|move)\s+(?P<target2>.+?)\s+(?:to|under|as)\s+(?P<cat2>[A-Za-z][A-Za-z0-9 &/_-]{1,40}))"
    r"[\s.!]*$",
    re.IGNORECASE,
)
_UPDATE_AMOUNT_RE = re.compile(
    r"^\s*(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:change|update|set)\s+(?P<target>.+?)(?:'s)?\s+(?:amount|price|total)\s+to\s+"
    rf"(?:(?P<sym>{CURRENCY_SYMBOL_PATTERN})\s*|(?P<code_before>[A-Za-z]{{3}})\s+)?"
    r"(?P<amt>\d[\d,]*(?:\.\d{1,2})?)(?:\s*(?P<code_after>[A-Za-z]{3}))?"
    r"[\s.!]*$",
    re.IGNORECASE,
)
_SET_BUDGET_RE = re.compile(
    r"^\s*(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:set|change|update)\s+(?:my\s+|the\s+)?"
    r"(?:(?P<cat1>[A-Za-z][A-Za-z0-9 &/_-]{1,40}?)\s+(?:monthly\s+)?(?:budget|limit|cap)"
    r"|(?:monthly\s+)?(?:budget|limit|cap)\s+(?:for|on)\s+(?P<cat2>[A-Za-z][A-Za-z0-9 &/_-]{1,40}?))"
    rf"\s+to\s+(?:(?P<sym>{CURRENCY_SYMBOL_PATTERN})\s*|(?P<code_before>[A-Za-z]{{3}})\s+)?"
    r"(?P<amt>\d[\d,]*(?:\.\d{1,2})?)(?:\s*(?P<code_after>[A-Za-z]{3}))?"
    r"[\s.!]*$",
    re.IGNORECASE,
)
_CREATE_ENTRY_RE = re.compile(
    r"^\s*(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:add|log|record|create)\s+(?:a\s+|an\s+|new\s+)?"
    r"(?P<body>.+?)[\s.!]*$",
    re.IGNORECASE,
)
_AMOUNT_TOKEN_RE = re.compile(
    rf"(?:(?P<sym>{CURRENCY_SYMBOL_PATTERN})\s*(?P<amt1>\d[\d,]*(?:\.\d{{1,2}})?)"
    rf"|\b(?P<code_before>{_ISO_CURRENCY_ALT})\s+(?P<amt2>\d[\d,]*(?:\.\d{{1,2}})?)"
    rf"|(?P<amt3>\d[\d,]*(?:\.\d{{1,2}})?)\s*(?P<code_after>{_ISO_CURRENCY_ALT})\b)",
    re.IGNORECASE,
)
_CANCEL_ACK_RE = re.compile(
    r"^\s*(?:cancelled|canceled|ok(?:ay)?,?\s+cancelled)\b",
    re.IGNORECASE,
)
_SHORT_CAT_CORRECTION_RE = re.compile(
    r"^\s*(?:no[,\s]+|actually[,\s]+|make\s+it\s+|change\s+(?:it|category)\s+to\s+"
    r"|category\s+(?:is|should\s+be)\s+|it'?s\s+|its\s+)"
    r"(?:a\s+|an\s+)?(?P<cat>[A-Za-z][A-Za-z0-9 &/_-]{1,35})[\s.!]*$",
    re.IGNORECASE,
)

# Target phrase patterns
_SUB_NOISE_TARGET_RE = re.compile(
    r"\b(?:the|my|a|an|subscription|subscriptions|plan|plans|membership|memberships"
    r"|recurring|renewal|renewals|auto[- ]?renew(?:al|ing)?|charge|charges|billing)\b",
    re.IGNORECASE,
)

# Subscription deterministic command patterns
_SUB_CADENCE_WORD_ALT = (
    r"daily|weekly|bi-?weekly|fortnightly|monthly|bi-?monthly|quarterly"
    r"|semi-?annual(?:ly)?|bi-?annual(?:ly)?|yearly|annual(?:ly)?"
)
_SUB_SLASH_CADENCE_RE = re.compile(
    r"/\s*(?P<unit>day|d|wk|week|mo|month|qtr|quarter|yr|year)\b",
    re.IGNORECASE,
)
_SUB_PER_CADENCE_RE = re.compile(
    r"\b(?:per|a)\s+(?P<unit>day|week|month|quarter|year)\b",
    re.IGNORECASE,
)
_SUB_EVERY_DAY_OF_MONTH_RE = re.compile(
    rf"\bevery\s+(?:year\s+on\s+(?:the\s+)?)?(?P<day>[0-3]?\d)(?:st|nd|rd|th)?\s+"
    rf"(?:of\s+)?(?P<mon>{_MONTH_TOKEN_ALT})\b",
    re.IGNORECASE,
)
_SUB_EVERY_MONTH_DAY_RE = re.compile(
    rf"\bevery\s+(?:year\s+on\s+(?:the\s+)?)?(?P<mon>{_MONTH_TOKEN_ALT})\s+"
    r"(?P<day>[0-3]?\d)(?:st|nd|rd|th)?\b",
    re.IGNORECASE,
)
_SUB_EVERY_N_RE = re.compile(
    r"\bevery\s+(?P<num>\d{1,3}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|other)\s+"
    r"(?P<unit>days?|weeks?|months?|years?|quarters?)\b",
    re.IGNORECASE,
)
_SUB_EVERY_SINGLE_RE = re.compile(
    r"\bevery\s+(?P<unit>day|week|month|year|quarter)\b",
    re.IGNORECASE,
)
_SUB_CADENCE_WORD_RE = re.compile(
    rf"\b(?P<word>{_SUB_CADENCE_WORD_ALT})\b",
    re.IGNORECASE,
)
_SUB_BILLING_DAY_RE = re.compile(
    r"\b(?:on\s+(?:the\s+)?(?:day\s+)?(?P<d1>[0-3]?\d)(?:st|nd|rd|th)(?:\s+of\s+(?:each|every)\s+month)?"
    r"|on\s+day\s+(?P<d2>[0-3]?\d)(?:st|nd|rd|th)?"
    r"|billing\s+(?:day|date)(?:\s*[:=]\s*|\s+(?:to|is)\s+|\s+)(?:the\s+)?(?P<d3>[0-3]?\d)(?:st|nd|rd|th)?"
    r"|every\s+(?P<d4>[0-3]?\d)(?:st|nd|rd|th)(?:\s+of\s+(?:each|every)\s+month)?)\b",
    re.IGNORECASE,
)
_SUB_START_DATE_RE = re.compile(
    rf"\b(?:starting|starts?|beginning|from)\s+(?:on\s+)?(?P<date>{_FLEX_DATE_FRAGMENT})\b",
    re.IGNORECASE,
)
_SUB_SIGNAL_RE = re.compile(
    rf"\b(?:subscriptions?|recurring|auto[- ]?renew(?:s|al|ing)?|memberships?|subscribe|{_SUB_CADENCE_WORD_ALT})\b"
    r"|\bevery\s+(?:(?:\d{1,3}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|other)\s+)?"
    r"(?:days?|weeks?|months?|years?|quarters?)\b"
    rf"|\bevery\s+(?:year\s+on\s+(?:the\s+)?)?(?:[0-3]?\d(?:st|nd|rd|th)?\s+(?:of\s+)?(?:{_MONTH_TOKEN_ALT})"
    rf"|(?:{_MONTH_TOKEN_ALT})\s+[0-3]?\d(?:st|nd|rd|th)?)\b"
    r"|/\s*(?:day|wk|week|mo|month|qtr|quarter|yr|year)\b"
    r"|\b(?:per|a)\s+(?:day|week|month|quarter|year)\b",
    re.IGNORECASE,
)
_EVERY_INT_CHECK_RE = re.compile(
    r"\bevery\s+(?P<num>-?\d{1,6})\s+(?P<unit>days?|weeks?|months?|years?|quarters?)\b",
    re.IGNORECASE,
)

_CANCEL_SUB_RE = re.compile(
    r"^\s*(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:(?:cancel|end|terminate)\s+(?:my\s+|the\s+)?(?P<t1>.+?)"
    r"|(?:stop|turn\s+off|disable)\s+(?:my\s+|the\s+)?(?:(?:auto[- ]?)?renew(?:ing|al)?\s+(?:for\s+|on\s+|of\s+)?)?(?P<t2>.+?)"
    r"\s+(?:(?:auto[- ]?)?renew(?:al|ing|s)?|subscription|plan|membership)"
    r"|(?:stop|turn\s+off|disable)\s+(?:(?:auto[- ]?)?renew(?:ing|al)?\s+(?:for\s+|on\s+|of\s+)?)(?P<t3>.+?)"
    r"|unsubscribe\s+(?:from\s+)?(?:my\s+|the\s+)?(?P<t4>.+?))"
    r"[\s.!]*$",
    re.IGNORECASE,
)
_PAUSE_SUB_RE = re.compile(
    r"^\s*(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:(?:pause|hold|suspend|freeze)\s+(?:my\s+|the\s+)?(?P<t1>.+?)"
    r"|put\s+(?:my\s+|the\s+)?(?P<t2>.+?)\s+on\s+hold)"
    r"[\s.!]*$",
    re.IGNORECASE,
)
_RESUME_SUB_RE = re.compile(
    r"^\s*(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:resume|unpause|reactivate|restart|re-?enable)\s+(?:my\s+|the\s+)?(?P<target>.+?)"
    r"[\s.!]*$",
    re.IGNORECASE,
)
_DELETE_SUB_RE = re.compile(
    r"^\s*(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:delete|remove)\s+(?:my\s+|the\s+)?"
    r"(?:(?P<t1>.+?)\s+(?:subscription|recurring(?:\s+(?:charge|plan|payment|bill))?|plan|membership)"
    r"|(?:subscription|recurring\s+(?:charge|plan))\s+(?:for\s+)?(?P<t2>.+?))"
    r"[\s.!]*$",
    re.IGNORECASE,
)
_MOVE_SUB_BILLING_DAY_RE = re.compile(
    r"^\s*(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:move|change|update|set|make)\s+(?:my\s+|the\s+)?"
    r"(?P<target>.+?)(?:'s)?\s+"
    r"(?:(?:subscription\s+)?(?:billing|renewal|charge)\s+(?:day|date)\s+to\s+"
    r"|(?:subscription\s+)?(?:bill|charge|renew)\s+on\s+)"
    r"(?P<spec>.+?)[\s.!]*$",
    re.IGNORECASE,
)
_UPDATE_SUB_GENERIC_RE = re.compile(
    r"^\s*(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:change|update|switch|set|make|convert)\s+(?:my\s+|the\s+)?"
    r"(?P<target>.+?)(?:'s)?\s+"
    r"(?:(?P<verb>charge|bill|renew)\s+(?P<rest1>.+?)"
    r"|(?P<sub_word>subscription|plan|membership)\s+(?:(?P<field>category|amount|price|cadence|billing|cycle)\s+)?to\s+(?P<rest2>.+?)"
    r"|(?:(?:billing|cadence|cycle|schedule|frequency|renewal)\s+)?to\s+(?P<rest3>.+?))"
    r"[\s.!]*$",
    re.IGNORECASE,
)
_ENTRY_FIELD_SUFFIX_RE = re.compile(
    r"\b(?:amount|total|category|entry|bill|invoice|receipt|transaction)\s*$", re.IGNORECASE
)
_PRICE_SUFFIX_RE = re.compile(r"\b(?:price|cost|rate|fee)\s*$", re.IGNORECASE)
_SUB_INCOME_RE = re.compile(
    r"\b(?:income|salary|retainer|freelance|revenue|client|dividend|received)\b", re.IGNORECASE
)
_CREATE_SUB_COUNTERPARTY_RE = re.compile(
    r"\b(?:from|for|to|at)\s+([A-Za-z0-9][A-Za-z0-9 &'._-]{1,50}?)"
    r"(?=\s+(?:on|starting|starts|for|at|from)|$)",
    re.IGNORECASE,
)
_CREATE_SUB_NOISE_RE = re.compile(
    r"\b(?:subscriptions?|recurring|auto[- ]?renew(?:s|al|ing)?|memberships?"
    r"|plans?|charges?|charged|billed|renews?|expense|income|payment|bill|new"
    r"|for|at|to|from|on|in|of|the|a|an|my)\b",
    re.IGNORECASE,
)
_CREATE_SUB_DESC_NOISE_RE = re.compile(
    r"\b(?:charged|billed|renews?|auto[- ]?renew(?:s|al|ing)?"
    r"|for|at|to|from|on|in|of|the|a|an|my)\b",
    re.IGNORECASE,
)
_CREATE_SUB_RE = re.compile(
    r"^\s*(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:(?:add|create|log|record|track|set\s+up|setup|start)\s+(?:a\s+|an\s+|new\s+|my\s+)?"
    r"|(?:charge|bill)\s+"
    r"|subscribe\s+(?:me\s+)?to\s+)"
    r"(?P<body>.+?)[\s.!]*$",
    re.IGNORECASE,
)


def _detect_unsupported_currency(text: str) -> str | None:
    """Detect an unsupported 3-letter currency code adjacent to an amount in user text."""
    for pat in (_KNOWN_UNSUPPORTED_BEFORE_RE, _KNOWN_UNSUPPORTED_AFTER_RE):
        if m := pat.search(text):
            code = m.group(1).upper()
            if code not in _ISO_CURRENCIES:
                return code
    for pat in (_UPPER_CURRENCY_BEFORE_RE, _UPPER_CURRENCY_AFTER_RE):
        for m in pat.finditer(text):
            code = m.group(1)
            if code not in _ISO_CURRENCIES and code not in _NON_CURRENCY_UPPER_WORDS:
                return code
    return None


def _has_invalid_cadence_interval(text: str) -> bool:
    for m in _EVERY_INT_CHECK_RE.finditer(text):
        num = int(m.group("num"))
        _, mult = _CADENCE_NORMALIZE_MAP[m.group("unit").lower()]
        if num < 1 or num * mult > 366:
            return True
    return False


def _parse_money(raw: str) -> Decimal | None:
    if not isinstance(raw, str):
        return None
    cleaned = raw.replace(",", "").strip()
    if not cleaned or len(cleaned) > 40:
        return None
    try:
        dec = Decimal(cleaned)
    except (InvalidOperation, ValueError):
        return None
    if not dec.is_finite() or dec <= 0 or dec >= MAX_MONEY_AMOUNT:
        return None
    quantized = dec.quantize(Decimal("0.01"))
    if quantized <= 0 or quantized >= MAX_MONEY_AMOUNT:
        return None
    return quantized


def _default_year_from_month(month: str | None) -> int:
    if month and len(month) >= 4 and month[:4].isdigit():
        return int(month[:4])
    return ledger_today().year


def _parse_flexible_date(raw: str | None, *, default_year: int | None = None) -> date | None:
    if not raw:
        return None
    if iso_match := _ISO_DATE_RE.search(raw):
        try:
            parsed = date.fromisoformat(iso_match.group(1))
            if 1900 <= parsed.year <= 9998:
                return parsed
        except ValueError:
            pass
    if dmy_match := _DMY_DATE_RE.search(raw):
        day_num = int(dmy_match.group("day"))
        mon_num = int(dmy_match.group("mon"))
        year_num = int(dmy_match.group("year"))
        if 1900 <= year_num <= 9998 and 1 <= mon_num <= 12 and 1 <= day_num <= 31:
            try:
                return date(year_num, mon_num, day_num)
            except ValueError:
                pass
    if re.search(r"\byesterday\b", raw, re.IGNORECASE):
        return ledger_today() - timedelta(days=1)
    if re.search(r"\btoday\b", raw, re.IGNORECASE):
        return ledger_today()
    year_fallback = default_year or ledger_today().year
    for pattern in (_DAY_MONTH_DATE_RE, _MONTH_DAY_DATE_RE):
        if match := pattern.search(raw):
            mon_num = _MONTH_LOOKUP.get(match.group("mon").lower())
            day_num = int(match.group("day"))
            year_num = int(match.group("year")) if match.group("year") else year_fallback
            if mon_num and 1900 <= year_num <= 9998 and 1 <= day_num <= 31:
                try:
                    return date(year_num, mon_num, day_num)
                except ValueError:
                    continue
    return None


def _parse_target_date(text: str, *, default_year: int | None = None) -> date:
    return _parse_flexible_date(text, default_year=default_year) or ledger_today()


def _safe_iso_date(raw: str | None, *, default_year: int | None = None) -> date | None:
    return _parse_flexible_date(raw, default_year=default_year)


def _strip_date_phrases(text: str) -> str:
    cleaned = _DATE_CLAUSE_RE.sub(" ", text)
    cleaned = _ISO_DATE_RE.sub(" ", cleaned)
    cleaned = _DMY_DATE_RE.sub(" ", cleaned)
    cleaned = _DAY_MONTH_DATE_RE.sub(" ", cleaned)
    cleaned = _MONTH_DAY_DATE_RE.sub(" ", cleaned)
    cleaned = re.sub(r"\b(?:today|yesterday)\b", " ", cleaned, flags=re.IGNORECASE)
    return " ".join(cleaned.split()).strip()


def _clean_sub_target(raw: str) -> str:
    cleaned = _SUB_NOISE_TARGET_RE.sub(" ", raw)
    cleaned = cleaned.strip(" ,.;:-\"'`")
    return " ".join(cleaned.split()).strip(" ,.;:-\"'`")


def _extract_sub_cadence_fields(
    text: str,
) -> tuple[CadenceUnit | None, int | None, int | None, int | None]:
    text = re.sub(r"\s+", " ", text).strip()
    unit: CadenceUnit | None = None
    interval: int | None = None
    billing_day: int | None = None
    billing_month: int | None = None

    if m := _SUB_EVERY_DAY_OF_MONTH_RE.search(text):
        day = int(m.group("day"))
        mon = _MONTH_LOOKUP.get(m.group("mon").lower())
        if 1 <= day <= 31 and mon:
            unit, interval, billing_day, billing_month = "year", 1, day, mon
    elif m := _SUB_EVERY_MONTH_DAY_RE.search(text):
        day = int(m.group("day"))
        mon = _MONTH_LOOKUP.get(m.group("mon").lower())
        if 1 <= day <= 31 and mon:
            unit, interval, billing_day, billing_month = "year", 1, day, mon

    if unit is None:
        if m := _SUB_EVERY_N_RE.search(text):
            raw_num = m.group("num").lower()
            step = _NUMBER_WORD_MAP.get(raw_num)
            if step is None:
                step = int(raw_num)
            mapped_unit, mult = _CADENCE_NORMALIZE_MAP[m.group("unit").lower()]
            total = step * mult
            if step >= 1 and 1 <= total <= 366:
                unit = mapped_unit  # type: ignore[assignment]
                interval = total
        elif m := _SUB_EVERY_SINGLE_RE.search(text):
            mapped_unit, step = _CADENCE_NORMALIZE_MAP[m.group("unit").lower()]
            unit = mapped_unit  # type: ignore[assignment]
            interval = step
        elif m := _SUB_CADENCE_WORD_RE.search(text):
            mapped_unit, step = _CADENCE_NORMALIZE_MAP[m.group("word").lower()]
            unit = mapped_unit  # type: ignore[assignment]
            interval = step
        elif m := _SUB_SLASH_CADENCE_RE.search(text):
            short = m.group("unit").lower()
            slash_map: dict[str, tuple[CadenceUnit, int]] = {
                "d": ("day", 1),
                "day": ("day", 1),
                "wk": ("week", 1),
                "week": ("week", 1),
                "mo": ("month", 1),
                "month": ("month", 1),
                "qtr": ("month", 3),
                "quarter": ("month", 3),
                "yr": ("year", 1),
                "year": ("year", 1),
            }
            unit, interval = slash_map[short]
        elif m := _SUB_PER_CADENCE_RE.search(text):
            mapped_unit, step = _CADENCE_NORMALIZE_MAP[m.group("unit").lower()]
            unit = mapped_unit  # type: ignore[assignment]
            interval = step

    if billing_day is None and (m := _SUB_BILLING_DAY_RE.search(text)):
        raw_d = m.group("d1") or m.group("d2") or m.group("d3") or m.group("d4")
        if raw_d and 1 <= int(raw_d) <= 31:
            billing_day = int(raw_d)

    if unit == "year" and (billing_month is None or billing_day is None):
        for pat in (_DAY_MONTH_DATE_RE, _MONTH_DAY_DATE_RE):
            if m := pat.search(text):
                mon = _MONTH_LOOKUP.get(m.group("mon").lower())
                day = int(m.group("day"))
                if mon and 1 <= day <= 31:
                    if billing_month is None:
                        billing_month = mon
                    if billing_day is None:
                        billing_day = day
                    break

    return unit, interval, billing_day, billing_month


def _extract_money_and_currency(
    text: str, default_currency: str
) -> tuple[Decimal | None, str | None, re.Match[str] | None]:
    amt_match = _AMOUNT_TOKEN_RE.search(text)
    if not amt_match:
        return None, None, None
    raw_amt = amt_match.group("amt1") or amt_match.group("amt2") or amt_match.group("amt3")
    parsed_amt = _parse_money(raw_amt or "")
    if parsed_amt is None:
        return None, None, None
    explicit_curr: str | None = None
    if sym := amt_match.group("sym"):
        explicit_curr = _clean_currency(sym)
    elif code := (amt_match.group("code_before") or amt_match.group("code_after")):
        up = code.upper()
        if up in _ISO_CURRENCIES:
            explicit_curr = up
    return parsed_amt, explicit_curr or default_currency.strip().upper(), amt_match


def _strip_subscription_cadence_phrases(text: str) -> str:
    cleaned = _SUB_START_DATE_RE.sub(" ", text)
    cleaned = _SUB_EVERY_DAY_OF_MONTH_RE.sub(" ", cleaned)
    cleaned = _SUB_EVERY_MONTH_DAY_RE.sub(" ", cleaned)
    cleaned = _SUB_EVERY_N_RE.sub(" ", cleaned)
    cleaned = _SUB_EVERY_SINGLE_RE.sub(" ", cleaned)
    cleaned = _SUB_SLASH_CADENCE_RE.sub(" ", cleaned)
    cleaned = _SUB_PER_CADENCE_RE.sub(" ", cleaned)
    cleaned = _SUB_BILLING_DAY_RE.sub(" ", cleaned)
    cleaned = _SUB_CADENCE_WORD_RE.sub(" ", cleaned)
    cleaned = _strip_date_phrases(cleaned)
    return " ".join(cleaned.split()).strip()


def _parse_cancel(text: str, year_hint: int, default_currency: str) -> dict[str, Any] | None:
    if not (m := _CANCEL_SUB_RE.match(text)) or _CANCEL_ACK_RE.match(text):
        return None
    raw = m.group("t1") or m.group("t2") or m.group("t3") or m.group("t4") or ""
    target = _clean_sub_target(raw.strip())
    return {"action_type": "cancel_subscription", "target_query": target} if target else None


def _parse_pause(text: str, year_hint: int, default_currency: str) -> dict[str, Any] | None:
    if not (m := _PAUSE_SUB_RE.match(text)):
        return None
    target = _clean_sub_target((m.group("t1") or m.group("t2") or "").strip())
    return {"action_type": "pause_subscription", "target_query": target} if target else None


def _parse_resume(text: str, year_hint: int, default_currency: str) -> dict[str, Any] | None:
    if not (m := _RESUME_SUB_RE.match(text)):
        return None
    target = _clean_sub_target(m.group("target") or "")
    return {"action_type": "resume_subscription", "target_query": target} if target else None


def _parse_delete(text: str, year_hint: int, default_currency: str) -> dict[str, Any] | None:
    # Needs subscription, plan or recurring wording, so "delete Adobe" stays an entry delete.
    if not (m := _DELETE_SUB_RE.match(text)):
        return None
    target = _clean_sub_target((m.group("t1") or m.group("t2") or "").strip())
    return {"action_type": "delete_subscription", "target_query": target} if target else None


def _billing_date_fields(spec: str, year_hint: int) -> dict[str, Any]:
    """Read a new billing date ("2027-01-15", "March 3", "the 4th") into plan fields."""
    if iso_m := _ISO_DATE_RE.search(spec):
        if parsed := _parse_flexible_date(iso_m.group(1), default_year=year_hint):
            return {"next_charge_on": parsed.isoformat(), "billing_day": parsed.day}
        return {"next_charge_on": iso_m.group(1)}
    for pattern in (_DAY_MONTH_DATE_RE, _MONTH_DAY_DATE_RE):
        if dm := pattern.search(spec):
            month_number = _MONTH_LOOKUP.get(dm.group("mon").lower())
            day = int(dm.group("day"))
            if month_number and 1 <= day <= 31:
                return {"billing_month": month_number, "billing_day": day}
    if day_m := re.search(r"\b(?:the\s+)?(?:day\s+)?([0-3]?\d)(?:st|nd|rd|th)?\b", spec, re.I):
        if 1 <= (day := int(day_m.group(1))) <= 31:
            return {"billing_day": day}
    return {}


def _parse_billing_day_move(
    text: str, year_hint: int, default_currency: str
) -> dict[str, Any] | None:
    if not (m := _MOVE_SUB_BILLING_DAY_RE.match(text)):
        return None
    target = _clean_sub_target(m.group("target") or "")
    spec = (m.group("spec") or "").strip()
    if not target or not spec or not (fields := _billing_date_fields(spec, year_hint)):
        return None
    return {"action_type": "update_subscription", "target_query": target, **fields}


def _has_entry_field_suffix(target: str) -> bool:
    return bool(_ENTRY_FIELD_SUFFIX_RE.search(target))


def _is_entry_field_edit(text: str) -> bool:
    """True for entry edits such as "Update Adobe amount to $95" or "Change Adobe category to
    hosting", which never become subscription commands."""
    m = _UPDATE_SUB_GENERIC_RE.match(text)
    return bool(
        m
        and _has_entry_field_suffix((m.group("target") or "").strip())
        and not m.group("sub_word")
        and not m.group("verb")
    )


def _new_price(rest: str, default_currency: str) -> tuple[Decimal | None, str | None]:
    """Return the price an update names and its currency when written explicitly."""
    amount, currency, amount_match = _extract_money_and_currency(rest, default_currency)
    explicit = bool(
        amount_match
        and (
            amount_match.group("sym")
            or amount_match.group("code_before")
            or amount_match.group("code_after")
        )
    )
    unsupported = _detect_unsupported_currency(rest) if amount_match is None else None
    if amount is None and unsupported is not None:
        if number := re.search(r"\b(\d[\d,]*(?:\.\d{1,2})?)\b", rest):
            return _parse_money(number.group(1)), unsupported
    if amount is None and re.fullmatch(r"\d[\d,]*(?:\.\d{1,2})?", rest):
        return _parse_money(rest), None
    return amount, currency if explicit else None


def _parse_update(text: str, year_hint: int, default_currency: str) -> dict[str, Any] | None:
    if not (m := _UPDATE_SUB_GENERIC_RE.match(text)) or _is_entry_field_edit(text):
        return None
    raw_target = (m.group("target") or "").strip()
    sub_word = m.group("sub_word")
    rest = (m.group("rest1") or m.group("rest2") or m.group("rest3") or "").strip()
    target = _clean_sub_target(_PRICE_SUFFIX_RE.sub("", raw_target))
    if not target or not rest:
        return None
    args: dict[str, Any] = {"action_type": "update_subscription", "target_query": target}
    unit, interval, billing_day, billing_month = _extract_sub_cadence_fields(rest)
    if unit is not None:
        args["cadence_unit"] = unit
        args["cadence_interval"] = interval or 1
    if billing_day is not None:
        args["billing_day"] = billing_day
    if billing_month is not None:
        args["billing_month"] = billing_month
    amount, currency = _new_price(rest, default_currency)
    if amount is not None:
        args["amount"] = str(amount)
        if currency:
            args["currency"] = currency
    if sub_word and (m.group("field") or "").lower() == "category":
        args["category"] = rest
    elif sub_word and len(args) == 2 and re.fullmatch(r"[A-Za-z][A-Za-z0-9 &/_-]{1,35}", rest):
        if inferred := infer_category(None, rest, "expense", existing=rest):
            args["category"] = inferred
    changes_schedule = any(k in args for k in ("cadence_unit", "billing_day", "billing_month"))
    entry_suffix = _has_entry_field_suffix(raw_target)
    if (
        changes_schedule
        or (sub_word and len(args) > 2)
        or (amount is not None and not entry_suffix)
    ):
        return args
    return None


def _new_subscription_names(cleaned_body: str) -> tuple[str | None, str]:
    """Return the vendor and description a new-subscription command names."""
    counterparty: str | None = None
    if from_m := _CREATE_SUB_COUNTERPARTY_RE.search(cleaned_body):
        counterparty = _clean_sub_target(from_m.group(1)) or None
    if not counterparty:
        stripped = " ".join(_CREATE_SUB_NOISE_RE.sub(" ", cleaned_body).split()).strip(" ,.;:-")
        counterparty = stripped or None
    if not counterparty:
        return None, ""
    if counterparty == counterparty.lower():
        counterparty = counterparty.title()
    raw_desc = " ".join(_CREATE_SUB_DESC_NOISE_RE.sub(" ", cleaned_body).split()).strip(" ,.;:-")
    if raw_desc and raw_desc.casefold() != counterparty.casefold():
        return counterparty, raw_desc[0].upper() + raw_desc[1:]
    return counterparty, f"{counterparty} subscription"


def _parse_create(text: str, year_hint: int, default_currency: str) -> dict[str, Any] | None:
    if not (m := _CREATE_SUB_RE.match(text)) or not _SUB_SIGNAL_RE.search(text):
        return None
    body = (m.group("body") or "").strip()
    amount, currency, amount_match = _extract_money_and_currency(body, default_currency)
    if amount is None or amount_match is None:
        if (unsupported := _detect_unsupported_currency(body)) is None:
            return None
        number = re.search(r"\b(\d[\d,]*(?:\.\d{1,2})?)\b", body)
        amount = _parse_money(number.group(1)) if number else Decimal("1.00")
        if amount is None:
            return None
        # The resolver replies that the currency is unsupported.
        return {
            "action_type": "create_subscription",
            "counterparty": "Subscription",
            "amount": str(amount),
            "currency": unsupported,
            "cadence_unit": "month",
            "cadence_interval": 1,
        }

    unit, interval, billing_day, billing_month = _extract_sub_cadence_fields(body)
    unit = unit or "month"
    interval = interval or 1
    start_date: date | None = None
    raw_start_date: str | None = None
    if sm := _SUB_START_DATE_RE.search(body):
        raw_start_date = sm.group("date").strip()
        start_date = _parse_flexible_date(raw_start_date, default_year=year_hint)
    direction = "income" if _SUB_INCOME_RE.search(body) else "expense"
    without_money = (body[: amount_match.start()] + " " + body[amount_match.end() :]).strip()
    counterparty, description = _new_subscription_names(
        _strip_subscription_cadence_phrases(without_money)
    )
    if counterparty is None:
        return None
    desc_for_cat = re.sub(r"\bsubscriptions?\b", " ", description, flags=re.IGNORECASE).strip()
    category = (
        infer_category(counterparty, None, direction)
        or infer_category(counterparty, desc_for_cat or None, direction)
        or infer_category(counterparty, description, direction)
        or ("income" if direction == "income" else "software")
    )
    args: dict[str, Any] = {
        "action_type": "create_subscription",
        "counterparty": counterparty,
        "description": description,
        "category": category,
        "direction": direction,
        "amount": str(amount),
        "currency": currency,
        "cadence_unit": unit,
        "cadence_interval": interval,
    }
    if billing_day is not None and unit in {"month", "year"}:
        args["billing_day"] = billing_day
    if billing_month is not None and unit == "year":
        args["billing_month"] = billing_month
    if start_date is not None:
        args["start_on"] = start_date.isoformat()
    elif raw_start_date is not None:
        args["start_on"] = raw_start_date
    return args


SubscriptionParser = Callable[[str, int, str], dict[str, Any] | None]
# Tried in order; the first parser that reads the text wins.
_SUBSCRIPTION_PARSERS: tuple[SubscriptionParser, ...] = (
    _parse_cancel,
    _parse_pause,
    _parse_resume,
    _parse_delete,
    _parse_billing_day_move,
    _parse_update,
)


def parse_subscription_command(
    question: str,
    *,
    month: str,
    default_currency: str = "USD",
) -> dict[str, Any] | None:
    """Parse a natural-language subscription command into ``ActionPlanArgs`` fields."""
    text = re.sub(r"\s+", " ", question).strip()
    if (
        not text
        or "?" in text
        or _READ_QUESTION_START_RE.match(text)
        or _SET_BUDGET_RE.match(text)
        or _has_invalid_cadence_interval(text)
    ):
        return None
    year_hint = _default_year_from_month(month)
    for parse in _SUBSCRIPTION_PARSERS:
        if (args := parse(text, year_hint, default_currency)) is not None:
            return args
    if _is_entry_field_edit(text):
        return None
    return _parse_create(text, year_hint, default_currency)
