"""Cleaners for scalar draft fields returned by a model: text, dates, amounts, and currencies."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from ledger.fx import RATES_TO_USD
from ledger.schemas import DraftValues

_EMPTY_TOKENS = frozenset({"", "null", "none", "n/a", "na", "unknown", "-"})
_DATE_FORMATS = (
    "%Y-%m-%d", "%Y/%m/%d", "%d.%m.%Y", "%d/%m/%Y", "%d-%m-%Y",
    "%B %d, %Y", "%b %d, %Y", "%d %B %Y", "%d %b %Y",
)
_MAX_AMOUNT = Decimal("1000000000")
_SUPPORTED_CURRENCIES = frozenset(RATES_TO_USD)

# "$" and "¥" alone are shared by many currencies; a letter prefix names one of them.
_DOLLAR_PREFIXES = {
    "US": "USD", "USD": "USD", "C": "CAD", "CA": "CAD", "CAD": "CAD", "A": "AUD", "AU": "AUD",
    "AUD": "AUD", "NZ": "NZD", "HK": "HKD", "S": "SGD", "SG": "SGD", "R": "BRL", "MX": "MXN",
    "MEX": "MXN", "NT": "TWD",
}
_YEN_PREFIXES = {"JP": "JPY", "CN": "CNY", "RMB": "CNY"}
_CURRENCY_SIGNS = {
    "€": "EUR", "£": "GBP", "₾": "GEL", "₺": "TRY", "₹": "INR", "₩": "KRW", "₪": "ILS",
    "₴": "UAH", "₸": "KZT", "₼": "AZN", "֏": "AMD", "฿": "THB", "円": "JPY", "ZŁ": "PLN",
    "KČ": "CZK", "RMB": "CNY",
}
_CURRENCY_WORDS = {
    "EURO": "EUR", "EUROS": "EUR", "POUND": "GBP", "POUNDS": "GBP", "LARI": "GEL",
    "LARIS": "GEL", "YEN": "JPY", "YUAN": "CNY", "REAIS": "BRL", "RUPEE": "INR", "RUPEES": "INR",
    "ZLOTY": "PLN", "FORINT": "HUF", "HRYVNIA": "UAH", "TENGE": "KZT", "BAHT": "THB",
}


def _alternation(words: dict[str, str]) -> str:
    return "|".join(sorted(map(re.escape, words), key=len, reverse=True))


_SYMBOL_PATTERN = (
    rf"(?<![A-Z])(?P<dollar>{_alternation(_DOLLAR_PREFIXES)})?\$"
    rf"|(?<![A-Z])(?P<yen>{_alternation(_YEN_PREFIXES)})?[¥￥]"
    rf"|(?<![A-Z])(?P<sign>{_alternation(_CURRENCY_SIGNS)})(?![A-Z])"
)
_SYMBOL_RE = re.compile(_SYMBOL_PATTERN, re.IGNORECASE)
# One currency symbol token, for embedding in other parsers; resolve it with _clean_currency.
CURRENCY_SYMBOL_PATTERN = (
    rf"(?<![A-Za-z])(?:(?:{_alternation(_DOLLAR_PREFIXES)})?\$"
    rf"|(?:{_alternation(_YEN_PREFIXES)})?[¥￥]|(?:{_alternation(_CURRENCY_SIGNS)})(?![A-Za-z]))"
)
_CODE_RE = re.compile(r"(?<![A-Za-z])[A-Z]{3}(?![A-Za-z])")
# Currency evidence in a document is read next to the drafted amount only, so ISO-looking words
# elsewhere ("SHOWER GEL", "AMD 9800X3D", a converted "approx. 500.00 EUR") are not evidence.
_NUMBER_RE = re.compile(r"(?<![\d.,])\d(?:[\d.,]{0,18}\d)?(?!\d)")
_ISO_CODE = r"(?-i:(?<![A-Za-z])(?P<code>[A-Z]{3})(?![A-Za-z]))"
_BEFORE_AMOUNT_RE = re.compile(rf"(?:{_SYMBOL_PATTERN}|{_ISO_CODE})[ \t]?\Z", re.IGNORECASE)
_AFTER_AMOUNT_RE = re.compile(rf"[ \t]?(?:{_SYMBOL_PATTERN}|{_ISO_CODE})", re.IGNORECASE)
# An ISO code written before an amount counts only at the start of a line, after punctuation or
# after a total label ("Total: EUR 5.00", "Amount due EUR 5.00"); after another word it is part
# of a name, as in "SHOWER GEL 4.99".
_CODE_LEAD_RE = re.compile(
    r"(?:[^\w\s]|\b(?:total|subtotal|amount|due|paid|charge|balance|sum|price|pay)\w*)[ \t]*\Z",
    re.IGNORECASE,
)
_PRICES_IN = r"(?:prices?|amounts?)\s{1,3}(?:are\s{1,3})?in\s{1,3}"
# "Currency: CAD" or "All prices in MXN" states the currency of the document's amounts. An
# "Original currency" or "Foreign currency" field, or a code written with another amount
# ("Foreign currency: EUR 45.00"), describes a foreign original next to a card charge instead.
_CURRENCY_LABEL_RE = re.compile(
    rf"(?P<foreign>\b(?i:original|foreign)\W{{1,3}})?"
    rf"\b(?i:currency\W{{0,3}}|{_PRICES_IN})(?P<code>[A-Z]{{3}})(?![A-Za-z])"
    r"(?:[ \t]?(?P<number>\d[\d.,]*))?"
)


def _clean_str(value: object, max_len: int) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if cleaned.casefold() in _EMPTY_TOKENS:
        return None
    return cleaned[:max_len]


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


def _clean_amount(value: object) -> Decimal | None:
    """Parse a money amount, keeping its sign: a negative total is a credit, not an expense."""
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
        parsed = Decimal(raw)
    except InvalidOperation:
        return None
    if not parsed.is_finite():
        return None
    quantized = parsed.quantize(Decimal("0.01"))
    if quantized == 0 or abs(quantized) >= _MAX_AMOUNT:
        return None
    return quantized


def _symbol_currency(match: re.Match[str]) -> tuple[str | None, str | None]:
    """Return (specific, ambiguous) for one ``_SYMBOL_PATTERN`` match."""
    prefix, yen, sign = match.group("dollar"), match.group("yen"), match.group("sign")
    if sign:
        return _CURRENCY_SIGNS[sign.upper()], None
    if prefix:
        return _DOLLAR_PREFIXES[prefix.upper()], None
    if yen:
        return _YEN_PREFIXES[yen.upper()], None
    return None, "USD" if match.group().endswith("$") else "JPY"


def _symbol_currencies(text: str) -> tuple[list[str], list[str]]:
    """Return (specific, ambiguous) currency codes named by symbols in ``text``, in order."""
    specific: list[str] = []
    ambiguous: list[str] = []
    for match in _SYMBOL_RE.finditer(text):
        named, shared = _symbol_currency(match)
        if named:
            specific.append(named)
        else:
            ambiguous.append(shared)
    return specific, ambiguous


def _clean_currency(value: object) -> str | None:
    """Map a model's currency field to a supported ISO code, or None when it names none.

    Specific evidence (an ISO code, a prefixed symbol such as R$ or CN¥, a unique sign such as
    €, or a currency name) wins over a bare "$" or "¥", which only fall back to USD or JPY.
    """
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if cleaned.casefold() in _EMPTY_TOKENS:
        return None
    upper = cleaned.upper()
    if upper in _SUPPORTED_CURRENCIES:
        return upper
    specific, ambiguous = _symbol_currencies(upper)
    specific += _CODE_RE.findall(upper)
    specific += [
        _CURRENCY_WORDS[word] for word in re.findall(r"\w+", upper) if word in _CURRENCY_WORDS
    ]
    if "DOLLAR" in upper:
        ambiguous.append("USD")
    return next(
        (code for code in (*specific, *ambiguous) if code in _SUPPORTED_CURRENCIES), None
    )


def _code_leads_amount(text: str, code_start: int) -> bool:
    window_start = max(0, code_start - 40)
    line_break = text.rfind("\n", window_start, code_start)
    lead = text[line_break + 1 if line_break >= 0 else window_start : code_start]
    at_line_start = line_break >= 0 or window_start == 0
    return (at_line_start and not lead.strip()) or bool(_CODE_LEAD_RE.search(lead))


def _amount_currencies(text: str, amount: Decimal) -> tuple[frozenset[str], bool]:
    """Return the supported currencies written right next to ``amount`` in ``text``, and
    whether a bare "$" or "¥", which names no single currency, sits next to it."""
    specific: set[str] = set()
    bare = False
    for number in _NUMBER_RE.finditer(text):
        if _clean_amount(number.group()) != amount:
            continue
        start, end = number.span()
        before = _BEFORE_AMOUNT_RE.search(text, max(0, start - 6), start)
        after = _AFTER_AMOUNT_RE.match(text, end)
        if (before is None and text[start - 1 : start].isalpha()) or (
            after is None and text[end : end + 1].isalpha()
        ):
            # Part of a model number or size such as 9800X3D or A4.
            continue
        for match in (before, after):
            if match is None:
                continue
            if code := match.group("code"):
                if match is after or _code_leads_amount(text, match.start("code")):
                    specific.add(code)
                continue
            named, _ = _symbol_currency(match)
            if named:
                specific.add(named)
            else:
                bare = True
    return frozenset(specific & _SUPPORTED_CURRENCIES), bare


def _labelled_currencies(text: str, amount: Decimal | None) -> frozenset[str]:
    """Return the supported currencies that labels in ``text`` give the document's amounts."""
    codes = {
        match["code"]
        for match in _CURRENCY_LABEL_RE.finditer(text)
        if not match["foreign"]
        and (amount is None or match["number"] is None or _clean_amount(match["number"]) == amount)
    }
    return frozenset(codes) & _SUPPORTED_CURRENCIES


def _ground_draft_currency(draft: DraftValues, text: str) -> DraftValues:
    """Correct the model's currency only on specific evidence in the document.

    Evidence is read in order: a currency written next to the drafted amount ("R$ 500,00",
    "500.00 EUR"), then a currency label ("Currency: CAD", "All prices in MXN"), then a
    prefixed symbol or unique sign anywhere in the text. A label for a foreign original
    ("Original currency: EUR") is not evidence, and when a bare "$" or "¥" sits next to the
    amount, no sign elsewhere is either. Evidence that names several other currencies clears
    the field so the reviewer chooses.
    """
    if draft.currency is None:
        return draft
    amount = abs(draft.amount) if draft.amount else None
    evidence, bare = _amount_currencies(text, amount) if amount else (frozenset(), False)
    if not evidence:
        evidence = _labelled_currencies(text, amount)
    if not evidence and not bare:
        evidence = frozenset(_symbol_currencies(text)[0]) & _SUPPORTED_CURRENCIES
    if not evidence or draft.currency in evidence:
        return draft
    grounded = next(iter(evidence)) if len(evidence) == 1 else None
    return draft.model_copy(update={"currency": grounded})


def _enforce_supported_draft_currency(draft: DraftValues) -> DraftValues:
    if draft.currency is not None and draft.currency.strip().upper() not in _SUPPORTED_CURRENCIES:
        return draft.model_copy(update={"currency": None})
    return draft
