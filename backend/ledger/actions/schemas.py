"""Pydantic schemas, normalization, aliases, currency metadata, and reply helpers."""

from __future__ import annotations

import math
import re
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ledger.fx import RATES_TO_USD

_EMPTY_PLAN_TOKENS = frozenset({"", "null", "none", "n/a", "na", "undefined"})
_SUBSCRIPTION_ACTION_TYPES = frozenset({
    "create_subscription",
    "update_subscription",
    "cancel_subscription",
    "pause_subscription",
    "resume_subscription",
    "delete_subscription",
})


class ActionPlanArgs(BaseModel):
    model_config = ConfigDict(extra="ignore")

    action_type: Literal[
        "mark_paid",
        "mark_open",
        "update_entry",
        "delete_entry",
        "create_entry",
        "set_budget",
        "create_subscription",
        "update_subscription",
        "cancel_subscription",
        "pause_subscription",
        "resume_subscription",
        "delete_subscription",
    ] = Field(
        description=(
            "Action to propose: mark_paid, mark_open, update_entry, delete_entry, "
            "create_entry, set_budget, create_subscription, update_subscription, "
            "cancel_subscription, pause_subscription, resume_subscription, or delete_subscription."
        )
    )
    target_query: str | None = Field(
        default=None,
        max_length=200,
        description=(
            "For existing entries or subscriptions: vendor/counterparty name, invoice reference, "
            "plan keyword (like 'gym'), or 'all unpaid bills'. Null for create actions."
        ),
    )
    counterparty: str | None = Field(
        default=None,
        max_length=160,
        description=(
            "Clean vendor, merchant, or client name (e.g. 'Wissoli Petroleum', 'Netflix', 'Figma'). "
            "Never a date."
        ),
    )
    reference: str | None = Field(
        default=None,
        max_length=160,
        description="Invoice or receipt reference number, if mentioned.",
    )
    description: str | None = Field(
        default=None,
        max_length=1000,
        description="Concise description of the purchase, service, payment, or subscription.",
    )
    category: str | None = Field(
        default=None,
        max_length=80,
        description=(
            "Lowercase canonical category (groceries, fuel, dining, transport, housing, "
            "utilities, health, shopping, entertainment, software, hosting, design, travel, "
            "education, supplies, services, hardware, operations, salary, revenue, freelance, "
            "refund, income)."
        ),
    )
    direction: Literal["income", "expense"] | None = Field(
        default=None,
        description="'expense' for money spent/bills or 'income' for money received.",
    )
    status: Literal["paid", "open"] | None = Field(
        default=None,
        description="'paid' if already paid/settled, or 'open' if unpaid/pending.",
    )
    amount: str | None = Field(
        default=None,
        max_length=40,
        description="Positive decimal amount string without currency symbol (e.g. '400.00').",
    )
    currency: str | None = Field(
        default=None,
        max_length=16,
        description="3-letter ISO currency code (e.g. 'USD', 'EUR', 'GBP', 'GEL').",
    )
    issued_on: str | None = Field(
        default=None,
        max_length=40,
        description="ISO date YYYY-MM-DD when the expense/invoice occurred or was issued.",
    )
    paid_on: str | None = Field(
        default=None,
        max_length=40,
        description="ISO date YYYY-MM-DD when it was paid, or null if open/unpaid.",
    )
    monthly_limit: str | None = Field(
        default=None,
        max_length=40,
        description="Positive decimal monthly budget limit for set_budget (e.g. '400.00').",
    )
    cadence_unit: Literal["day", "week", "month", "year"] | None = Field(
        default=None,
        description="Recurring billing unit for subscriptions: 'day', 'week', 'month', or 'year'.",
    )
    cadence_interval: int | None = Field(
        default=None,
        ge=1,
        le=366,
        description=(
            "Positive integer interval between subscription billing cycles "
            "(e.g. 1 for monthly, 3 for every 3 months)."
        ),
    )
    billing_day: int | None = Field(
        default=None,
        ge=1,
        le=31,
        description="Day of month (1-31) when a monthly or yearly subscription bills.",
    )
    billing_month: int | None = Field(
        default=None,
        ge=1,
        le=12,
        description="Calendar month (1-12, e.g. 10 for October) when a yearly subscription bills.",
    )
    start_on: str | None = Field(
        default=None,
        max_length=40,
        description="ISO date YYYY-MM-DD when a subscription starts, or null.",
    )
    next_charge_on: str | None = Field(
        default=None,
        max_length=40,
        description="ISO date YYYY-MM-DD of the next subscription charge, or null.",
    )
    end_on: str | None = Field(
        default=None,
        max_length=40,
        description="Optional ISO date YYYY-MM-DD when a subscription ends, or null.",
    )
    notes: str | None = Field(
        default=None,
        max_length=1000,
        description="Optional note for a subscription, or null.",
    )


_INT_PLAN_FIELDS = frozenset({"cadence_interval", "billing_day", "billing_month"})
_CADENCE_NORMALIZE_MAP: dict[str, tuple[str, int]] = {
    "day": ("day", 1),
    "days": ("day", 1),
    "daily": ("day", 1),
    "week": ("week", 1),
    "weeks": ("week", 1),
    "weekly": ("week", 1),
    "biweekly": ("week", 2),
    "bi-weekly": ("week", 2),
    "fortnightly": ("week", 2),
    "month": ("month", 1),
    "months": ("month", 1),
    "monthly": ("month", 1),
    "bimonthly": ("month", 2),
    "bi-monthly": ("month", 2),
    "quarter": ("month", 3),
    "quarters": ("month", 3),
    "quarterly": ("month", 3),
    "semiannual": ("month", 6),
    "semi-annual": ("month", 6),
    "semiannually": ("month", 6),
    "semi-annually": ("month", 6),
    "biannual": ("month", 6),
    "bi-annual": ("month", 6),
    "year": ("year", 1),
    "years": ("year", 1),
    "yearly": ("year", 1),
    "annual": ("year", 1),
    "annually": ("year", 1),
}
_NUMBER_WORD_MAP: dict[str, int] = {
    "one": 1,
    "two": 2,
    "other": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
}

_CURRENCY_SYMBOLS: dict[str, str] = {
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
    "₾": "GEL",
    "¥": "JPY",
}
_ISO_CURRENCIES = frozenset(RATES_TO_USD)
_ISO_CURRENCY_ALT = "|".join(sorted(_ISO_CURRENCIES))
_KNOWN_UNSUPPORTED_CURRENCIES = frozenset({
    "AFN", "ANG", "AOA", "ARS", "AWG", "BAM", "BBD", "BDT", "BGN", "BHD", "BIF",
    "BMD", "BND", "BOB", "BSD", "BTC", "BWP", "BYN", "BZD", "CDF", "CLP", "COP",
    "CRC", "CVE", "DJF", "DOP", "DZD", "EGP", "ERN", "ETB", "ETH", "FJD", "FKP",
    "GHS", "GIP", "GMD", "GNF", "GTQ", "GYD", "HNL", "HRK", "HTG", "IDR", "IQD",
    "IRR", "ISK", "JMD", "JOD", "KES", "KGS", "KHR", "KMF", "KWD", "KYD", "LAK",
    "LBP", "LKR", "LRD", "LSL", "LYD", "MAD", "MDL", "MGA", "MKD", "MMK", "MNT",
    "MOP", "MRU", "MUR", "MVR", "MWK", "MYR", "MZN", "NAD", "NGN", "NIO", "NPR",
    "OMR", "PAB", "PEN", "PGK", "PHP", "PKR", "PYG", "QAR", "RSD", "RUB", "RWF",
    "SBD", "SCR", "SDG", "SHP", "SLE", "SOS", "SRD", "STN", "SYP", "SZL", "TJS",
    "TMT", "TND", "TTD", "TZS", "UGX", "UYU", "UZS", "VES", "VND", "VUV", "WST",
    "XAF", "XCD", "XOF", "XPF", "YER", "ZMW", "ZWL", "ZZZ",
})
_NON_CURRENCY_UPPER_WORDS = frozenset({
    "JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC",
    "MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN",
    "FOR", "THE", "AND", "PER", "DAY", "HRS", "MIN", "SEC", "QTY", "PCS", "TAX", "VAT",
    "TIP", "FEE", "OFF", "NEW", "OLD", "PRO", "MAX", "VIA", "INC", "LLC", "LTD", "REF",
    "INV", "NUM", "EST", "PST", "UTC", "GMT", "GPS", "VPN", "API", "DNS", "AWS", "APP",
    "WEB", "GYM", "GAS", "CAR", "BUS", "CAB", "BAR", "PUB", "DOC", "PDF", "TXT", "JPG",
    "PNG", "CSV", "SQL", "SUB", "ALL", "ONE", "TWO", "SIX", "TEN", "PAY", "ADD", "SET",
})

_MONTH_LOOKUP: dict[str, int] = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}
_MONTH_TOKEN_ALT = "|".join(sorted(_MONTH_LOOKUP, key=len, reverse=True))

_ACTION_TYPE_ALIASES: dict[str, str] = {
    "pay": "mark_paid",
    "settle": "mark_paid",
    "mark_as_paid": "mark_paid",
    "unpay": "mark_open",
    "reopen": "mark_open",
    "mark_unpaid": "mark_open",
    "edit": "update_entry",
    "edit_entry": "update_entry",
    "edit_document": "update_entry",
    "update": "update_entry",
    "update_document": "update_entry",
    "delete": "delete_entry",
    "remove": "delete_entry",
    "remove_entry": "delete_entry",
    "add": "create_entry",
    "add_entry": "create_entry",
    "create": "create_entry",
    "budget": "set_budget",
    "update_budget": "set_budget",
    "add_subscription": "create_subscription",
    "new_subscription": "create_subscription",
    "subscribe": "create_subscription",
    "edit_subscription": "update_subscription",
    "change_subscription": "update_subscription",
    "modify_subscription": "update_subscription",
    "stop_subscription": "cancel_subscription",
    "end_subscription": "cancel_subscription",
    "unsubscribe": "cancel_subscription",
    "hold_subscription": "pause_subscription",
    "suspend_subscription": "pause_subscription",
    "unpause_subscription": "resume_subscription",
    "reactivate_subscription": "resume_subscription",
    "restart_subscription": "resume_subscription",
    "remove_subscription": "delete_subscription",
}


def _coerce_int(value: object, *, high: int = 366) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return int(value)
    if isinstance(value, Decimal):
        if not value.is_finite():
            return None
        return int(value)
    if isinstance(value, str):
        stripped = value.strip().casefold()
        if stripped in _EMPTY_PLAN_TOKENS:
            return None
        if high == 12 and stripped in _MONTH_LOOKUP:
            return _MONTH_LOOKUP[stripped]
        if stripped in _NUMBER_WORD_MAP:
            return _NUMBER_WORD_MAP[stripped]
        match = re.search(r"-?\d+", stripped)
        if match:
            return int(match.group())
    return None


def _coerce_bounded_int(value: object, *, low: int, high: int) -> int | None:
    num = _coerce_int(value, high=high)
    if num is None:
        return None
    return num if low <= num <= high else None


def normalize_action_plan_args(raw: dict[str, Any]) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for key in ActionPlanArgs.model_fields:
        val = raw.get(key)
        if val is None:
            cleaned[key] = None
            continue
        if key in _INT_PLAN_FIELDS:
            bounds = {"cadence_interval": (1, 366), "billing_day": (1, 31), "billing_month": (1, 12)}
            lo, hi = bounds[key]
            if key == "cadence_interval":
                # Preserve explicit finite out-of-range integers (e.g. 0 or 500) so callers reject
                # them instead of silently clamping to 1.
                cleaned[key] = _coerce_int(val, high=hi)
            else:
                cleaned[key] = _coerce_bounded_int(val, low=lo, high=hi)
            continue
        if isinstance(val, float) and not math.isfinite(val):
            cleaned[key] = None
            continue
        if isinstance(val, Decimal) and not val.is_finite():
            cleaned[key] = None
            continue
        if isinstance(val, (int, float, Decimal)):
            cleaned[key] = str(val)
            continue
        if isinstance(val, str):
            stripped = val.strip()
            if stripped.casefold() in _EMPTY_PLAN_TOKENS:
                cleaned[key] = None
            else:
                cleaned[key] = stripped
            continue
        cleaned[key] = val

    if isinstance(cleaned.get("action_type"), str):
        at = cleaned["action_type"].lower().replace("-", "_").replace(" ", "_")
        cleaned["action_type"] = _ACTION_TYPE_ALIASES.get(at, at)

    if isinstance(cleaned.get("cadence_unit"), str):
        cu = cleaned["cadence_unit"].lower().strip()
        if cu in _CADENCE_NORMALIZE_MAP:
            norm_unit, default_step = _CADENCE_NORMALIZE_MAP[cu]
            cleaned["cadence_unit"] = norm_unit
            if cleaned.get("cadence_interval") is None:
                cleaned["cadence_interval"] = default_step
            elif (
                isinstance(cleaned.get("cadence_interval"), int)
                and cleaned["cadence_interval"] >= 1
                and default_step > 1
                and cu in {"quarter", "quarters"}
            ):
                cleaned["cadence_interval"] = int(cleaned["cadence_interval"]) * default_step
        else:
            cleaned["cadence_unit"] = None

    if isinstance(cleaned.get("direction"), str):
        d = cleaned["direction"].lower()
        cleaned["direction"] = d if d in {"income", "expense"} else None

    if isinstance(cleaned.get("status"), str):
        s = cleaned["status"].lower()
        if s in {"unpaid", "pending", "open"}:
            cleaned["status"] = "open"
        elif s in {"paid", "settled"}:
            cleaned["status"] = "paid"
        else:
            cleaned["status"] = None

    if isinstance(cleaned.get("currency"), str):
        c = cleaned["currency"].strip().upper()
        if c in _CURRENCY_SYMBOLS:
            cleaned["currency"] = _CURRENCY_SYMBOLS[c]
        elif c in _ISO_CURRENCIES:
            cleaned["currency"] = c
        elif re.fullmatch(r"[A-Z]{3}", c):
            # Preserve unsupported 3-letter codes so resolution returns a helpful error
            # instead of silently rewriting to the workspace currency.
            cleaned["currency"] = c
        else:
            cleaned["currency"] = None

    return cleaned


def _format_money(amount: object, currency: str | None) -> str:
    code = (currency or "USD").strip().upper()
    try:
        dec = Decimal(str(amount)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return f"{code} {amount}"
    sym = {"USD": "$", "EUR": "€", "GBP": "£"}.get(code)
    if sym:
        return f"{sym}{dec:,.2f}"
    return f"{code} {dec:,.2f}"


def _action_reply(answer: str, actions: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "answer": answer,
        "citations": [],
        "summary": None,
        "proposed_actions": actions,
        "subscriptions_overview": None,
    }


def _unsupported_currency_reply(code: str) -> dict[str, Any]:
    sample = ", ".join(sorted(_ISO_CURRENCIES)[:10])
    return _action_reply(
        f"Currency '{code.strip().upper()}' is not supported. Supported currencies include "
        f"{sample} ({len(_ISO_CURRENCIES)} total). Please retry with a supported 3-letter currency code.",
        [],
    )
