"""Read-only Q&A with separate tool planning, execution and grounded answers."""

import inspect
import itertools
import json
import logging
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any, Literal, TypedDict
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from psycopg import Error as DatabaseError
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from ledger.actions import (
    ActionPlanArgs,
    normalize_action_plan_args,
    plan_proposed_action,
    resolve_action_plan,
)
from ledger.auth import DEMO_USER_ID
from ledger.categorize import ALL_CATEGORIES
from ledger.config import Settings
from ledger.db import format_range_label, summarize, summarize_all_time, summarize_range
from ledger.fx import quantize_money
from ledger.providers import Embedder, ModelProvider, Tool, ToolCall
from ledger.schemas import ledger_today
from ledger.search import Hit, references_from_query, search_documents
from ledger.subscriptions import list_subscriptions, materialize_due_subscriptions_pool
from ledger.tracing import observe, trace_event

logger = logging.getLogger(__name__)

_DEFAULT_LIST_SUBSCRIPTIONS = list_subscriptions

MAX_TOOL_CALLS = 2
TOTAL_METRICS = frozenset({
    "cash in", "cash out", "expense", "expenses", "income", "money", "spend",
    "spend money", "spending", "spending money", "spent money", "total",
})
MONTH_NUMBERS = {
    name: number
    for number, name in enumerate(
        "january february march april may june july august september october november december".split(),
        start=1,
    )
}
QUESTION_MONTH = re.compile(
    r"(?<![\w-])(?P<iso>[0-9]{4}-(?:0[1-9]|1[0-2]))(?![\w-])"
    rf"|\b(?:(?P<period>in|for|during)\s+)?(?P<name>{'|'.join(MONTH_NUMBERS)})\b"
    r"(?:[,\s]+(?P<year>[0-9]{4})\b)?",
    re.IGNORECASE,
)
_MULTI_MONTH_CONJ_RE = re.compile(
    rf"\b(?:in|for|during|between|from|compare)\s+(?:{'|'.join(MONTH_NUMBERS)})"
    rf"(?:\s+\d{{4}})?\s*(?:,|and|to|through|thru|vs\.?|versus|-)\s*"
    rf"(?:{'|'.join(MONTH_NUMBERS)})\b",
    re.IGNORECASE,
)
Query = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Category = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Month = Annotated[str, StringConstraints(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]
_MAX_SUMMARY_CATEGORIES = 8


class SummaryArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    month: Month | None = None
    category: Category | None = None
    categories: (
        Annotated[list[Category], Field(min_length=2, max_length=_MAX_SUMMARY_CATEGORIES)] | None
    ) = None
    scope: Literal["month", "all_time"] | None = None


class SearchArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: Query


class SubscriptionsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["active", "paused", "cancelled"] | None = None
    query: Query | None = None


def _summary_tool_schema() -> dict[str, Any]:
    schema = SummaryArgs.model_json_schema()
    schema["required"] = list(schema["properties"])
    for prop in schema["properties"].values():
        prop.pop("default", None)
    return schema


def _subscriptions_tool_schema() -> dict[str, Any]:
    schema = SubscriptionsArgs.model_json_schema()
    schema["required"] = list(schema["properties"])
    schema["additionalProperties"] = False
    for prop in schema["properties"].values():
        prop.pop("default", None)
    return schema


def _action_tool_schema() -> dict[str, Any]:
    schema = ActionPlanArgs.model_json_schema()
    schema["required"] = list(schema["properties"])
    schema["additionalProperties"] = False
    for prop in schema["properties"].values():
        prop.pop("default", None)
    return schema


TOOLS = [
    Tool(
        "summarize_ledger",
        (
            "Get approved cash income/expenses and open balances from the ledger. "
            "Use scope='all_time' with month=null for totals, category totals (like fuel or "
            "groceries), multi-month breakdowns, yearly spend, or questions without a specific "
            "month. Use scope='month' with month='YYYY-MM' only for a specific month or "
            "'this month'. Use category only when restricting to a single specific category, "
            "or categories (with category=null) when the user names several categories."
        ),
        _summary_tool_schema(),
    ),
    Tool(
        "search_documents",
        "Find source excerpts from documents using focused keywords, a vendor or an invoice reference.",
        SearchArgs.model_json_schema(),
    ),
    Tool(
        "list_subscriptions",
        (
            "Get the user's recurring subscriptions, monthly and annual recurring burn, "
            "upcoming 30-day renewals, and next charge dates. Pass status ('active', 'paused', "
            "'cancelled', or null for all) and an optional vendor query (or null)."
        ),
        _subscriptions_tool_schema(),
    ),
    Tool(
        "propose_ledger_action",
        (
            "Propose creating a manual ledger entry, editing or updating an existing entry or "
            "document, marking a bill or invoice paid or unpaid, deleting an entry, setting a "
            "monthly category budget, creating/updating/pausing/resuming/cancelling/deleting a "
            "recurring subscription, or applying a user's follow-up correction to a recently "
            "proposed or cancelled action. Extract clean vendor names (never dates), ISO dates "
            "(YYYY-MM-DD), 3-letter ISO currency codes, and canonical lowercase categories. "
            "Pass null for unused fields. Never call this for read-only questions."
        ),
        _action_tool_schema(),
    ),
]


@dataclass(frozen=True)
class Plan:
    summary: SummaryArgs | None = None
    search: SearchArgs | None = None
    action: ActionPlanArgs | None = None
    subscriptions: SubscriptionsArgs | None = None


class State(TypedDict, total=False):
    question: str
    month: str
    start_date: date | None
    end_date: date | None
    history: list[dict[str, str]]
    period_label: str | None
    casual: bool
    had_tool_calls: bool
    plan: Plan
    summary: dict | None
    summary_filters: dict | None
    subscriptions_overview: dict | None
    context_snapshot: dict | None
    all_time_snapshot: dict | None
    passages: list[Hit]
    action_reply: dict | None
    result: dict


def _current_month() -> str:
    return ledger_today().strftime("%Y-%m")


def _extract_question_months(question: str, selected_month: str | None = None) -> set[str]:
    anchor = selected_month or _current_month()
    months: set[str] = set()
    for match in QUESTION_MONTH.finditer(question):
        if iso := match["iso"]:
            year, number = map(int, iso.split("-"))
        elif match["year"] or match["period"]:
            year = int(match["year"] or anchor[:4])
            number = MONTH_NUMBERS[match["name"].lower()]
        else:
            continue
        if 1900 <= year <= 9998:
            months.add(f"{year:04d}-{number:02d}")
    return months


def month_from_question(question: str, selected_month: str | None = None) -> str | None:
    if _MULTI_MONTH_CONJ_RE.search(question):
        return None
    months = _extract_question_months(question, selected_month)
    return months.pop() if len(months) == 1 else None


def _asks_multiple_months(question: str, selected_month: str | None = None) -> bool:
    if _MULTI_MONTH_CONJ_RE.search(question):
        return True
    return len(_extract_question_months(question, selected_month)) > 1


_EMPTY_ARG_TOKENS = frozenset({"", "null", "none", "any", "n/a", "current"})
_ALL_TIME_ARG_TOKENS = frozenset({
    "all",
    "all_time",
    "all-time",
    "all time",
    "alltime",
    "overall",
    "lifetime",
    "ever",
})
_MONTH_SCOPE_TOKENS = frozenset({
    "month",
    "monthly",
    "single_month",
    "selected_month",
    "current_month",
    "period",
})
_QUERYABLE_CATEGORIES: tuple[str, ...] = ALL_CATEGORIES
_CATEGORY_QUERY_ALIASES: dict[str, str] = {
    "subscriptions": "software",
    "subscription": "software",
}
_CATEGORY_ALT = "|".join(
    re.escape(name)
    for name in sorted((*_QUERYABLE_CATEGORIES, *_CATEGORY_QUERY_ALIASES), key=len, reverse=True)
)
_CATEGORY_BEFORE_RE = re.compile(
    rf"\b(?:on|for|in|from|of|about|under|category(?:\s*[:=])?|all[- ]time|overall"
    rf"|total|my|how\s+much|show(?:\s+me)?|check|list|summarize)\s+"
    rf"(?P<cat>{_CATEGORY_ALT})\b"
    r"(?!\s+(?:tool|tools|charge|charges|invoice|invoices|subscription|subscriptions))",
    re.IGNORECASE,
)
_CATEGORY_AFTER_RE = re.compile(
    rf"\b(?P<cat>{_CATEGORY_ALT})\s+"
    r"(?:spend|spent|spending|expense|expenses|cost|costs|total|totals|budget|budgets"
    r"|breakdown|history|summary|entries|transactions?|by\s+month|per\s+month"
    r"|each\s+month|every\s+month|this\s+year|all\s+year|all[- ]time|across|over\s+time)\b",
    re.IGNORECASE,
)
_CATEGORY_ONLY_RE = re.compile(
    rf"^\s*(?P<cat>{_CATEGORY_ALT})[\s?!.]*$",
    re.IGNORECASE,
)
_CATEGORY_CONJ_RE = re.compile(
    rf"\b(?:and|or|&)\s+(?P<cat>{_CATEGORY_ALT})\b|,\s*(?P<cat2>{_CATEGORY_ALT})\b",
    re.IGNORECASE,
)
_EXPLICIT_CURRENT_MONTH_RE = re.compile(
    r"\b(?:this\s+month|current\s+month|selected\s+month|that\s+month|same\s+month"
    r"|for\s+the\s+month|in\s+the\s+month)\b",
    re.IGNORECASE,
)
_ALL_TIME_PHRASE_RE = re.compile(
    r"\b(?:"
    r"totals?"
    r"|all[- ]time"
    r"|overall"
    r"|ever"
    r"|so\s+far"
    r"|across\s+all(?:\s+months?)?"
    r"|across\s+(?:every|the)\s+months?"
    r"|every\s+month"
    r"|each\s+month"
    r"|by\s+month"
    r"|month[- ]by[- ]month"
    r"|monthly\s+breakdown"
    r"|per\s+month"
    r"|this\s+year"
    r"|all\s+year"
    r"|full\s+year"
    r"|yearly"
    r"|annual(?:ly)?"
    r"|in\s+(?:19|20)\d{2}(?!-\d{2})"
    r"|for\s+(?:19|20)\d{2}(?!-\d{2})"
    r"|history"
    r"|altogether"
    r"|in\s+all"
    r"|cumulative"
    r"|to\s+date"
    r"|how\s+much\s+have\s+i\s+(?:spent|paid|made|earned|received)"
    r"|all\s+(?:my\s+)?(?:months|spending|expenses|income|transactions|entries|records)"
    r")\b",
    re.IGNORECASE,
)
_VENDOR_NON_NAME_WORDS = (
    r"all|any|this|that|it|them|some|much|more|less|too|so|out|up|off|back|for|on|in|by"
    r"|my|the|a|an|home|work|once|least|most|first|last|date|time|full|part"
    r"|bills?|expenses?|invoices?|receipts?|rent|taxes?|fees?|items?|entries|entry"
    r"|balances?|amounts?|totals?|money|cash|costs?|charges?|subscriptions?|payments?|debts?"
    r"|online|already|yet|recently|next|every|each|per|with|via|using|through|to|at|from"
    r"|over|under|how|what|when|where|why|who|which|open|unpaid|paid|settled|pending"
    rf"|{_CATEGORY_ALT}"
)
_VENDOR_QUERY_RE = re.compile(
    r"\b(?i:vendors?|merchants?|counterpart(?:y|ies))\b"
    r"|\b(?i:spent|spend|spending|paid|pay)\s+(?i:at|with|to)\s+"
    rf"(?!(?i:{_VENDOR_NON_NAME_WORDS})\b)"
    r"[A-Za-z0-9][\w&'.-]+"
    r"|\b(?i:at|from)\s+"
    r"(?!(?i:all|any|this|that|the\s+(?:month|end|start|beginning|moment|time)"
    r"|my\b|a\b|an\b|home|work|once|least|most|first|last)\b)"
    r"[A-Z][\w&'.-]+"
    r"|\b(?i:pay|paid)\s+"
    rf"(?!(?i:{_VENDOR_NON_NAME_WORDS})\b)[A-Za-z][\w&'.-]+",
)
_SPECIFIC_VENDOR_CAPTURE_RE = re.compile(
    r"\b(?i:spent|spend|spending|paid|pay)\s+(?i:at|with|to)\s+"
    rf"(?!(?i:{_VENDOR_NON_NAME_WORDS})\b)"
    r"(?P<v1>[A-Za-z0-9][\w&'.-]*(?:\s+[A-Za-z0-9][\w&'.-]*){0,3})"
    r"|\b(?i:at|from)\s+"
    rf"(?!(?i:{_VENDOR_NON_NAME_WORDS})\b)"
    r"(?P<v2>[A-Z][\w&'.-]*(?:\s+[A-Z0-9][\w&'.-]*){0,3})"
    r"|\b(?i:pay|paid)\s+"
    rf"(?!(?i:{_VENDOR_NON_NAME_WORDS})\b)"
    r"(?P<v3>[A-Za-z][\w&'.-]*(?:\s+[A-Za-z0-9][\w&'.-]*){0,3})",
)
_VENDOR_DATE_WORD_RE = re.compile(
    rf"(?:{'|'.join(MONTH_NUMBERS)}|jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec"
    r"|monday|tuesday|wednesday|thursday|friday|saturday|sunday|today|yesterday|q[1-4]"
    r"|\d+(?:st|nd|rd|th)?|\d{4}-\d{2}(?:-\d{2})?)[.,]?",
    re.IGNORECASE,
)
_VENDOR_TAIL_STOP_RE = re.compile(
    r"\s+\b(?:in|for|on|during|this|last|next|total|overall|all|yet|already|so|across"
    r"|between|from|to|compared|vs\.?|versus|and|or)\b.*$",
    re.IGNORECASE,
)
_SPENDING_QUESTION_RE = re.compile(
    r"\b(spend|spent|spending|totals?|received|income|expenses?|balances?|open|unpaid|bills?"
    r"|net|cash|ledger|costs?|breakdown|history|all[- ]time|yearly|monthly"
    r"|how\s+am\s+i\s+doing|how'?s\s+my\s+(?:budget|month|spending))\b",
    re.IGNORECASE,
)
_DOC_LOOKUP_RE = re.compile(
    r"\b(receipt|receipts|invoice|invoices|document|documents|charge|charges|vendor|vendors"
    r"|explain|find|search|lookup|look\s+up|evidence|file|pdf|bought|buy)\b",
    re.IGNORECASE,
)
_SUBSCRIPTION_QUERY_RE = re.compile(
    r"\b(?:subscriptions?|recurring(?:\s+(?:charges?|bills?|payments?|expenses?|income|plans?))?"
    r"|renew(?:s|al|als|ing)?|auto[- ]?renew(?:s|al|ing)?|memberships?"
    r"|billing\s+(?:cycles?|days?|dates?|schedules?)"
    r"|active\s+plans?|paused\s+plans?|cancell?ed\s+plans?)\b",
    re.IGNORECASE,
)
_LEDGER_OR_DOC_KEYWORD_RE = re.compile(
    r"\b("
    r"spend|spent|spending|income|expense|expenses|receipt|receipts|invoice|invoices"
    r"|document|documents|budget|budgets|total|totals|paid|unpaid|open|balance|balances"
    r"|category|categories|vendor|vendors|charge|charges|bill|bills|entry|entries|ledger"
    r"|cash|net|summary|overview|report|breakdown|top|biggest|largest"
    r"|subscription|subscriptions|recurring|renew|renews|renewal|renewals|membership|memberships"
    rf"|{_CATEGORY_ALT}"
    r"|month|year|week|quarter|today|yesterday"
    r"|january|february|march|april|may|june|july|august|september|october|november|december"
    r")\b",
    re.IGNORECASE,
)
_CASUAL_CHAT_RE = re.compile(
    r"^\s*(?:hi+|hey+|hello+|yo+|hola|sup|good\s+(?:morning|afternoon|evening)"
    r"|what'?s\s+(?:good|up)|whats\s+(?:good|up)"
    r"|how\s+are\s+you|how'?s\s+it\s+going|hows\s+it\s+going"
    r"|thanks(?:\s+a\s+lot)?|thank\s+you|thx|ty"
    r"|cool|nice|ok|okay|bye|goodbye|see\s+ya|got\s+it|sounds\s+good"
    r"|help|what\s+can\s+you\s+do|who\s+are\s+you)"
    r"(?:\s+(?:there|man|dude|friend|bot|assistant))?[\s?!.,]*$",
    re.IGNORECASE,
)
_GENERAL_FINANCE_ADVICE_RE = re.compile(
    r"\b(50/30/20|emergency\s+fund|zero[- ]based\s+budget|envelope\s+method|compound\s+interest"
    r"|savings?\s+rate|debt\s+snowball|avalanche\s+method)\b"
    r"|^\s*(?:what\s+(?:is|are)\s+(?:a|an|the)\s+"
    r"|how\s+(?:do\s+i|should\s+i|can\s+i|to)\s+(?:budget|save|cut|reduce|manage|track|build|plan)"
    r"|(?:any\s+)?tips\s+(?:for|on|to)\b"
    r"|best\s+way\s+to\s+(?:budget|save|manage))",
    re.IGNORECASE,
)
_PERSONAL_DATA_QUERY_RE = re.compile(
    r"\b(my\s+(?:receipt|receipts|invoice|invoices|bill|bills|spending|expense|expenses|income"
    r"|entry|entries|ledger|total|totals|balance|balances|transactions?|charges?"
    r"|subscriptions?|recurring|plans?|memberships?|renewals?)"
    r"|did\s+i\s+(?:spend|pay|buy)|have\s+i\s+spent|how\s+much\s+(?:did|do)\s+i"
    r"|where\s+did\s+my\s+money|find\s+(?:invoice|receipt|document)|unpaid\s+bills?"
    r"|which\s+subscription|what\s+was\s+(?:that|the)\s+charge)\b",
    re.IGNORECASE,
)
_CONVERSATIONAL_RE = re.compile(
    r"^\s*(?:how\s+am\s+i\s+doing|how'?s\s+my\s+(?:budget|month|spending))\b[\s?!.,]*$",
    re.IGNORECASE,
)
_UNPAID_FOCUS_RE = re.compile(
    r"\b(?:unpaid|pending|overdue|outstanding"
    r"|open\s+(?:bills?|expenses?|invoices?|items?|balances?|receivables?|income|payables?))\b",
    re.IGNORECASE,
)
_BROAD_FLOW_RE = re.compile(
    r"\b(?:paid|settled|cash\s+(?:in|out|flow)|net\s+cash|how\s+am\s+i\s+doing)\b",
    re.IGNORECASE,
)
_BILL_OR_EXPENSE_RE = re.compile(
    r"\b(?:bills?|expenses?|payables?|to\s+pay|owe)\b",
    re.IGNORECASE,
)
_RECEIVABLE_OR_INCOME_RE = re.compile(
    r"\b(?:receivables?|income|revenue|owes?\s+me|owed\s+to\s+me)\b",
    re.IGNORECASE,
)


_RATIO_RE = re.compile(r"^\d{1,2}/\d{1,2}(?:/\d{1,2})?$")


def _has_invoice_reference(text: str) -> bool:
    return any(not _RATIO_RE.match(ref) for ref in references_from_query(text))


def _is_casual_chat(question: str, history: list[dict] | None = None) -> bool:
    text = question.strip()
    if not text:
        return True
    if _has_invoice_reference(text):
        return False
    if _LEDGER_OR_DOC_KEYWORD_RE.search(text):
        return False
    return bool(_CASUAL_CHAT_RE.match(text))


def _is_general_finance_advice(question: str) -> bool:
    text = question.strip()
    if not text or _has_invoice_reference(text):
        return False
    if month_from_question(text, _current_month()) is not None:
        return False
    if _PERSONAL_DATA_QUERY_RE.search(text):
        return False
    return bool(_GENERAL_FINANCE_ADVICE_RE.search(text))


def _categories_from_question(question: str) -> list[str]:
    """Return the categories a question restricts its totals to, in the order it names them."""
    has_category_word = "category" in question.casefold()
    positions: dict[str, int] = {}

    def add(match: re.Match[str], group: str) -> None:
        raw = match.group(group).casefold()
        mapped = _CATEGORY_QUERY_ALIASES.get(raw, raw)
        if mapped in TOTAL_METRICS and not has_category_word:
            return
        positions[mapped] = min(positions.get(mapped, match.start(group)), match.start(group))

    for pattern in (_CATEGORY_BEFORE_RE, _CATEGORY_AFTER_RE, _CATEGORY_ONLY_RE):
        for match in pattern.finditer(question):
            add(match, "cat")
    if not positions:
        return []
    for match in _CATEGORY_CONJ_RE.finditer(question):
        add(match, "cat" if match.group("cat") else "cat2")
    return sorted(positions, key=positions.__getitem__)


def _category_from_question(question: str) -> str | None:
    categories = _categories_from_question(question)
    return categories[0] if len(categories) == 1 else None


def _question_names_category(question_text: str, category: str) -> bool:
    """Return True when the casefolded question names ``category`` itself or through an alias,
    and not as a metric such as "expenses"."""
    if category in TOTAL_METRICS and "category" not in question_text:
        return False
    aliases = [alias for alias, target in _CATEGORY_QUERY_ALIASES.items() if target == category]
    names = [category, *aliases]
    return any(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", question_text) for name in names)


def _requested_categories(args: SummaryArgs) -> list[str]:
    return [args.category] if args.category else list(args.categories or [])


def _with_categories(args: SummaryArgs, names: list[str]) -> SummaryArgs:
    """Restrict a summary to ``names``: one category or several. With no names, or more than
    a summary can filter on, it covers every category."""
    unique = list(dict.fromkeys(names))
    if len(unique) == 1:
        return args.model_copy(update={"category": unique[0], "categories": None})
    several = unique if 1 < len(unique) <= _MAX_SUMMARY_CATEGORIES else None
    return args.model_copy(update={"category": None, "categories": several})


def _asks_about_vendor(question: str) -> bool:
    return bool(_VENDOR_QUERY_RE.search(question))


def _extract_vendor_query(question: str) -> str | None:
    match = _SPECIFIC_VENDOR_CAPTURE_RE.search(question)
    if not match:
        return None
    raw = match.group("v1") or match.group("v2") or match.group("v3") or ""
    cleaned = _VENDOR_TAIL_STOP_RE.sub("", raw).strip(" ?.!,:;\"'")
    # "from Jan 2026", "from Dec 1" or "pay Q1 taxes" name a period, not a vendor.
    words = cleaned.split()
    cleaned = " ".join(
        itertools.takewhile(lambda word: not _VENDOR_DATE_WORD_RE.fullmatch(word), words)
    )
    if len(cleaned) < 2:
        return None
    low = cleaned.casefold()
    if low in MONTH_NUMBERS or low in TOTAL_METRICS:
        return None
    return low


def _prioritize_vendor_entries(summary: dict | None, question: str) -> dict | None:
    """Move entries matching a queried vendor to the front so compaction never drops them."""
    if not isinstance(summary, dict):
        return summary
    raw_entries = summary.get("entries")
    if not isinstance(raw_entries, list) or len(raw_entries) <= 1:
        return summary
    vendor = _extract_vendor_query(question)
    if not vendor:
        return summary
    tokens = [tok for tok in re.split(r"\s+", vendor) if len(tok) >= 2]
    matching: list[Any] = []
    rest: list[Any] = []
    for item in raw_entries:
        if not isinstance(item, dict):
            rest.append(item)
            continue
        cp = str(item.get("counterparty") or "").casefold()
        desc = str(item.get("description") or "").casefold()
        ref = str(item.get("reference") or "").casefold()
        is_match = (
            vendor in cp
            or (len(vendor) >= 4 and (vendor in desc or vendor in ref))
            or (bool(tokens) and all(tok in cp or tok in desc for tok in tokens))
        )
        if is_match:
            matching.append(item)
        else:
            rest.append(item)
    if not matching or len(matching) == len(raw_entries):
        return summary
    return {**summary, "entries": [*matching, *rest]}


def _decimal_value(raw: object) -> Decimal:
    if raw is None:
        return Decimal("0")
    try:
        return Decimal(str(raw))
    except InvalidOperation:
        return Decimal("0")


def _summary_has_activity(summary: dict | None) -> bool:
    if not isinstance(summary, dict):
        return False
    entries = summary.get("entries")
    if isinstance(entries, list) and len(entries) > 0:
        return True
    return any(
        _decimal_value(summary.get(field)) > 0
        for field in ("income", "expenses", "open_income", "open_expenses")
    )


def _entry_is_open_in_summary(entry: dict, summary: dict) -> bool:
    status = str(entry.get("status") or "").casefold()
    paid_on = entry.get("paid_on")
    if summary.get("all_time"):
        return status == "open" or (status != "paid" and not paid_on)
    end_str = str(summary.get("end_date") or "")
    if paid_on is None:
        return True
    if end_str and str(paid_on) > end_str:
        return True
    return status == "open"


def _filter_summary_for_question(summary: dict | None, question: str) -> dict | None:
    """Narrow a ledger summary when the user asks specifically for unpaid/open bills or items."""
    if not isinstance(summary, dict):
        return summary
    if not _UNPAID_FOCUS_RE.search(question) or _BROAD_FLOW_RE.search(question):
        return summary

    wants_expense = bool(_BILL_OR_EXPENSE_RE.search(question))
    wants_income = bool(_RECEIVABLE_OR_INCOME_RE.search(question))
    if wants_expense and not wants_income:
        direction_filter: str | None = "expense"
    elif wants_income and not wants_expense:
        direction_filter = "income"
    else:
        direction_filter = None

    raw_entries = summary.get("entries")
    if not isinstance(raw_entries, list):
        return summary

    currency = str(summary.get("currency") or "USD")

    def money(value: Decimal) -> str:
        return str(quantize_money(value, currency))

    filtered_entries: list[dict] = []
    overall = _open_totals()
    months: dict[str, dict[str, Any]] = {}
    categories: dict[str, dict[str, Any]] = {}

    for item in raw_entries:
        if not isinstance(item, dict):
            continue
        if not _entry_is_open_in_summary(item, summary):
            continue
        direction = str(item.get("direction") or "").casefold()
        if direction_filter is not None and direction != direction_filter:
            continue
        filtered_entries.append(item)
        amt = _decimal_value(
            item.get("base_amount") if item.get("base_amount") is not None else item.get("amount")
        )
        category = str(item.get("category") or "").lower()
        buckets = [overall, categories.setdefault(category, _open_totals())]
        date_str = str(item.get("issued_on") or item.get("paid_on") or "")
        if len(date_str) >= 7 and re.fullmatch(r"\d{4}-\d{2}", date_str[:7]):
            buckets.append(months.setdefault(date_str[:7], _open_totals()))
        for bucket in buckets:
            bucket["count"] += 1
            if direction == "income":
                bucket["open_income"] += amt
            elif direction == "expense":
                bucket["open_expenses"] += amt

    def open_only(bucket: dict[str, Any]) -> dict[str, Any]:
        return {
            "income": money(Decimal(0)),
            "expenses": money(Decimal(0)),
            "open_income": money(bucket["open_income"]),
            "open_expenses": money(bucket["open_expenses"]),
            "count": bucket["count"],
        }

    updated = {
        **summary,
        **{key: value for key, value in open_only(overall).items() if key != "count"},
        "entries": filtered_entries,
    }
    if summary.get("monthly_breakdown"):
        updated["monthly_breakdown"] = [
            {"month": month_key, "label": _month_label(month_key) or month_key, **open_only(bucket)}
            for month_key, bucket in sorted(months.items())
        ]
    if "category_breakdown" in summary:
        updated["category_breakdown"] = [
            {"category": category, **open_only(bucket)}
            for category, bucket in sorted(categories.items())
        ]
    return updated


def _open_totals() -> dict[str, Any]:
    return {"open_income": Decimal(0), "open_expenses": Decimal(0), "count": 0}


def _clean_category_arg(raw: str) -> str | None:
    cleaned = raw.strip().casefold()
    if cleaned in {"", "null", "none", "all", "any", "n/a"}:
        return None
    return _CATEGORY_QUERY_ALIASES.get(cleaned, cleaned)


def _normalize_summary_args(arguments: dict[str, Any]) -> dict[str, Any]:
    normalized = {"month": None, "category": None, "categories": None, "scope": None, **arguments}

    raw_category = normalized.get("category")
    raw_categories = normalized.get("categories")
    if isinstance(raw_categories, str):
        raw_categories = raw_categories.split(",")
    if (raw_category is None or isinstance(raw_category, str)) and (
        raw_categories is None or isinstance(raw_categories, list)
    ):
        names = [
            cleaned
            for raw in [raw_category, *(raw_categories or [])]
            if isinstance(raw, str) and (cleaned := _clean_category_arg(raw))
        ]
        unique = list(dict.fromkeys(names))
        normalized["category"] = unique[0] if len(unique) == 1 else None
        normalized["categories"] = (
            unique if 1 < len(unique) <= _MAX_SUMMARY_CATEGORIES else None
        )

    raw_scope = normalized.get("scope")
    if isinstance(raw_scope, str):
        cleaned_scope = raw_scope.strip().casefold().replace("-", "_").replace(" ", "_")
        if cleaned_scope in {"", "null", "none", "any", "n/a"}:
            normalized["scope"] = None
        elif cleaned_scope in {
            "all",
            "all_time",
            "alltime",
            "overall",
            "lifetime",
            "ever",
            "total",
            "year",
            "yearly",
        }:
            normalized["scope"] = "all_time"
            normalized["month"] = None
        elif cleaned_scope in _MONTH_SCOPE_TOKENS:
            normalized["scope"] = "month"
        else:
            normalized["scope"] = cleaned_scope

    raw_month = normalized.get("month")
    if isinstance(raw_month, str):
        cleaned_month = raw_month.strip()
        lowered_month = cleaned_month.casefold()
        if lowered_month in _ALL_TIME_ARG_TOKENS:
            normalized["month"] = None
            normalized["scope"] = "all_time"
        elif lowered_month in _EMPTY_ARG_TOKENS:
            normalized["month"] = None
        elif re.fullmatch(r"\d{4}", cleaned_month):
            normalized["month"] = None
            normalized["scope"] = "all_time"
        elif not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", cleaned_month):
            if re.search(r"\b\d{4}\b", cleaned_month):
                parsed = month_from_question(f"in {cleaned_month}", _current_month())
                if parsed is not None:
                    normalized["month"] = parsed
                else:
                    normalized["month"] = cleaned_month
            else:
                normalized["month"] = cleaned_month
        else:
            normalized["month"] = cleaned_month

    if normalized.get("scope") == "all_time":
        normalized["month"] = None

    return normalized


def _normalize_subscriptions_args(arguments: dict[str, Any]) -> dict[str, Any]:
    normalized: dict[str, Any] = {"status": None, "query": None, **arguments}
    raw_status = normalized.get("status")
    if isinstance(raw_status, str):
        cleaned = raw_status.strip().casefold()
        if cleaned in {"", "null", "none", "all", "any", "n/a"}:
            normalized["status"] = None
        elif cleaned == "canceled":
            normalized["status"] = "cancelled"
        elif cleaned in {"active", "paused", "cancelled"}:
            normalized["status"] = cleaned
        else:
            normalized["status"] = None
    elif raw_status is not None:
        normalized["status"] = None

    raw_query = normalized.get("query")
    if isinstance(raw_query, str):
        cleaned_q = raw_query.strip()
        if cleaned_q.casefold() in {"", "null", "none", "all", "any", "n/a"}:
            normalized["query"] = None
        else:
            normalized["query"] = cleaned_q[:500]
    elif raw_query is not None:
        normalized["query"] = None
    return normalized


def _infer_subscription_status(question: str) -> Literal["active", "paused", "cancelled"] | None:
    if re.search(r"\bpaused\b", question, re.IGNORECASE):
        return "paused"
    if re.search(r"\bcancell?ed\b", question, re.IGNORECASE):
        return "cancelled"
    if re.search(r"\b(?:active|renews?\s+next|next\s+renewal|upcoming)\b", question, re.IGNORECASE):
        return "active"
    return None


def validated_plan(calls: list[ToolCall], question: str) -> Plan:
    summary = search = action = subscriptions = None
    widened_categories = False
    for call in calls[:MAX_TOOL_CALLS]:
        try:
            if call.name == "propose_ledger_action" and action is None:
                action = ActionPlanArgs.model_validate(
                    normalize_action_plan_args(call.arguments)
                )
            elif call.name == "list_subscriptions" and subscriptions is None:
                subscriptions = SubscriptionsArgs.model_validate(
                    _normalize_subscriptions_args(call.arguments)
                )
            elif call.name == "summarize_ledger":
                args = SummaryArgs.model_validate(_normalize_summary_args(call.arguments))
                if args.month:
                    year = date.fromisoformat(f"{args.month}-01").year
                    if not 1900 <= year <= 9998:
                        continue
                question_text = question.casefold()
                args = _with_categories(
                    args,
                    [
                        name
                        for name in _requested_categories(args)
                        if _question_names_category(question_text, name)
                    ],
                )
                if summary is None:
                    summary = args
                else:
                    requested = _requested_categories(summary)
                    extra = _requested_categories(args)
                    if requested and extra:
                        summary = _with_categories(summary, [*requested, *extra])
                    elif requested or extra:
                        # One call covers every category, so the combined summary does too.
                        summary = _with_categories(summary, [])
                        widened_categories = True
                    if args.scope == "all_time" and summary.scope != "all_time":
                        summary = summary.model_copy(update={"scope": "all_time", "month": None})
            elif call.name == "search_documents" and search is None:
                search = SearchArgs.model_validate(call.arguments)
        except (ValidationError, ValueError, OverflowError, TypeError):
            continue
    if action is not None:
        return Plan(None, None, action)
    if summary is None and search is None and subscriptions is None:
        if not calls and _CONVERSATIONAL_RE.match(question.strip()):
            summary = SummaryArgs(month=None, category=None)
        elif not calls and _SUBSCRIPTION_QUERY_RE.search(question) and not _DOC_LOOKUP_RE.search(question):
            subscriptions = SubscriptionsArgs(status=_infer_subscription_status(question), query=None)
        else:
            if not calls and (
                _SPENDING_QUESTION_RE.search(question)
                or _categories_from_question(question)
            ):
                summary = SummaryArgs(month=None, category=None)
            search = SearchArgs(query=question[:500])
    if summary is not None and not widened_categories:
        # A model often passes only the first of several named categories ("fuel" for "fuel and
        # groceries"); the question's own list then wins so the SQL totals cover all of them.
        named = _categories_from_question(question)
        if set(_requested_categories(summary)) < set(named):
            summary = _with_categories(summary, named)
    if search is not None:
        # Keep a supplied invoice identifier even if the model's search rewrite omits it.
        query_refs = set(references_from_query(search.query))
        missing = [value for value in references_from_query(question) if value not in query_refs]
        if missing:
            search = SearchArgs(query=" ".join([*missing, search.query])[:500])
    return Plan(summary, search, None, subscriptions)


def _accepts_kwarg(fn: Any, name: str) -> bool:
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    return name in params or any(
        param.kind is inspect.Parameter.VAR_KEYWORD for param in params.values()
    )


def _month_label(month: str | None) -> str | None:
    if not month or not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
        return month
    try:
        return date.fromisoformat(f"{month}-01").strftime("%B %Y")
    except ValueError:
        return month


def _summary_for_model(summary: dict | None, filters: dict | None) -> dict | None:
    """Attach the vendor and category filters behind ``summary`` so the model can tell which
    question its SQL totals answer."""
    if summary is None or filters is None:
        return summary
    return {**summary, "filters": filters}


def _call_choose_tools(
    provider: ModelProvider,
    question: str,
    month: str,
    tools: list[Tool],
    *,
    history: list[dict[str, str]] | None,
    period_label: str | None,
) -> list[ToolCall]:
    kwargs: dict[str, Any] = {}
    if history and _accepts_kwarg(provider.choose_tools, "history"):
        kwargs["history"] = history
    if period_label and _accepts_kwarg(provider.choose_tools, "period_label"):
        kwargs["period_label"] = period_label
    return provider.choose_tools(question, month, tools, **kwargs)


def _call_answer(
    provider: ModelProvider,
    question: str,
    passages: list[dict],
    has_summary: bool,
    *,
    history: list[dict[str, str]] | None,
    period_label: str | None,
    summary: dict | None,
    subscriptions_overview: dict | None = None,
):
    kwargs: dict[str, Any] = {}
    if history and _accepts_kwarg(provider.answer, "history"):
        kwargs["history"] = history
    if period_label and _accepts_kwarg(provider.answer, "period_label"):
        kwargs["period_label"] = period_label
    if summary is not None and _accepts_kwarg(provider.answer, "summary"):
        kwargs["summary"] = summary
    if subscriptions_overview is not None and _accepts_kwarg(
        provider.answer, "subscriptions_overview"
    ):
        kwargs["subscriptions_overview"] = subscriptions_overview
    return provider.answer(question, passages, has_summary, **kwargs)


def _call_converse(
    provider: ModelProvider,
    question: str,
    *,
    history: list[dict[str, str]] | None,
    summary: dict | None,
    period_label: str | None,
    context_snapshot: dict | None = None,
    all_time_snapshot: dict | None = None,
    is_casual: bool = False,
    subscriptions_overview: dict | None = None,
) -> str:
    converse_fn = getattr(provider, "converse", None)
    if callable(converse_fn):
        kwargs: dict[str, Any] = {
            "history": history,
            "summary": summary,
            "period_label": period_label,
        }
        if context_snapshot is not None and _accepts_kwarg(converse_fn, "context_snapshot"):
            kwargs["context_snapshot"] = context_snapshot
        if all_time_snapshot is not None and _accepts_kwarg(converse_fn, "all_time_snapshot"):
            kwargs["all_time_snapshot"] = all_time_snapshot
        if is_casual and _accepts_kwarg(converse_fn, "is_casual"):
            kwargs["is_casual"] = True
        if subscriptions_overview is not None and _accepts_kwarg(
            converse_fn, "subscriptions_overview"
        ):
            kwargs["subscriptions_overview"] = subscriptions_overview
        try:
            narrative = converse_fn(question, **kwargs)
            return narrative.answer
        except NotImplementedError:
            pass
    if subscriptions_overview is not None and summary is None:
        return "Here is your recurring subscriptions summary."
    if summary is not None:
        return "Here are the approved totals for the requested period."
    if is_casual:
        return "Hey! Ask me anytime about your spending, category budgets, or uploaded receipts."
    return "I couldn't find a matching source in your documents."


def _fetch_subscriptions_overview(
    pool: ConnectionPool,
    *,
    currency: str,
    status: Literal["active", "paused", "cancelled"] | None,
    query: str | None,
    user_id: UUID,
) -> dict | None:
    if not hasattr(pool, "connection") and list_subscriptions is _DEFAULT_LIST_SUBSCRIPTIONS:
        return None
    try:
        return list_subscriptions(
            pool,
            currency=currency,
            status=status,
            query=query,
            user_id=user_id,
            materialize=True,
        )
    except (DatabaseError, ValueError):
        logger.exception("Could not load the subscriptions overview for user %s.", user_id)
        return None


_SPOOFED_ACTION_MARKER_START_RE = re.compile(
    r"\[Proposed\s+action(?:\s*\([^)\r\n]*\))?\s*:",
    re.IGNORECASE,
)
_SPOOFED_READY_ADD_PROSE_RE = re.compile(
    r"Ready to add a (?:paid|open) (?:expense|income) for [^\r\n()]{1,160}\([^)\r\n]{1,160}\)\.?",
    re.IGNORECASE,
)


def _strip_spoofed_action_markers(text: str) -> str:
    """Strip LLM-emitted `[Proposed action ...]` marker syntax and spoofed draft prose."""
    if not text:
        return text
    cleaned = text
    if _SPOOFED_ACTION_MARKER_START_RE.search(cleaned):
        decoder = json.JSONDecoder()
        out: list[str] = []
        cursor = 0
        length = len(cleaned)
        while cursor < length:
            match = _SPOOFED_ACTION_MARKER_START_RE.search(cleaned, cursor)
            if match is None:
                out.append(cleaned[cursor:])
                break
            out.append(cleaned[cursor : match.start()])
            body_start = match.end()
            while body_start < length and cleaned[body_start] in " \t":
                body_start += 1
            next_end = -1
            if body_start < length and cleaned[body_start] == "{":
                try:
                    _, obj_end = decoder.raw_decode(cleaned, body_start)
                except ValueError:
                    obj_end = -1
                if obj_end != -1:
                    pos = obj_end
                    while pos < length and cleaned[pos] in " \t\r\n":
                        pos += 1
                    if pos < length and cleaned[pos] == "]":
                        next_end = pos + 1
            if next_end == -1:
                pos = body_start
                line_end = cleaned.find("\n", body_start)
                scan_limit = line_end if line_end != -1 else length
                while pos < scan_limit:
                    if cleaned[pos] == "]":
                        backslashes = 0
                        check = pos - 1
                        while check >= body_start and cleaned[check] == "\\":
                            backslashes += 1
                            check -= 1
                        if backslashes % 2 == 0:
                            next_end = pos + 1
                            break
                    pos += 1
                if next_end == -1:
                    next_end = scan_limit
            cursor = next_end
        cleaned = "".join(out)
    cleaned = _SPOOFED_READY_ADD_PROSE_RE.sub("", cleaned)
    cleaned = re.sub(r"[ \t]+\n", "\n", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


_MAX_QUESTION_CHARS = 4000
_MAX_HISTORY_TURNS = 12
_MAX_HISTORY_CONTENT_CHARS = 4000


def _sanitize_history(history: list[dict[str, str]] | None) -> list[dict[str, str]]:
    if not history:
        return []
    sanitized: list[dict[str, str]] = []
    for turn in history[-_MAX_HISTORY_TURNS:]:
        if not isinstance(turn, dict):
            continue
        role = str(turn.get("role") or "").strip().lower()
        if role not in {"user", "assistant"}:
            continue
        raw_content = turn.get("content")
        if not isinstance(raw_content, str):
            continue
        content = raw_content.replace("\x00", "").strip()[:_MAX_HISTORY_CONTENT_CHARS]
        if content:
            sanitized.append({"role": role, "content": content})
    return sanitized


def answer_question(
    pool: ConnectionPool,
    settings: Settings,
    provider: ModelProvider,
    embedder: Embedder,
    question: str,
    month: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    history: list[dict[str, str]] | None = None,
    *,
    user_id: UUID = DEMO_USER_ID,
) -> dict:
    clean_question = question.replace("\x00", "")[:_MAX_QUESTION_CHARS]
    resolved_month = (month or "").strip() or _current_month()
    clean_history = _sanitize_history(history)
    active_period_label = (
        format_range_label(start_date, end_date)
        if start_date is not None and end_date is not None
        else _month_label(resolved_month)
    )

    def plan(state: State) -> dict:
        if _is_casual_chat(state["question"], state.get("history")):
            return {"plan": Plan(None, None), "casual": True, "had_tool_calls": False}
        calls = _call_choose_tools(
            provider,
            state["question"],
            state["month"],
            TOOLS,
            history=state.get("history"),
            period_label=state.get("period_label"),
        )
        if not calls and (
            _is_general_finance_advice(state["question"])
            or (
                not _SPENDING_QUESTION_RE.search(state["question"])
                and not _DOC_LOOKUP_RE.search(state["question"])
                and not _SUBSCRIPTION_QUERY_RE.search(state["question"])
                and not _has_invoice_reference(state["question"])
                and month_from_question(state["question"], state["month"]) is None
                and not _categories_from_question(state["question"])
            )
        ):
            return {"plan": Plan(None, None), "casual": True, "had_tool_calls": False}
        return {
            "plan": validated_plan(calls, state["question"]),
            "casual": False,
            "had_tool_calls": bool(calls),
        }

    def use_tools(state: State) -> dict:
        if state.get("casual"):
            # Privacy: never query or ship financial snapshots to LLMs on casual chat.
            return {
                "summary": None,
                "subscriptions_overview": None,
                "passages": [],
                "context_snapshot": None,
                "all_time_snapshot": None,
            }
        if hasattr(pool, "connection"):
            try:
                materialize_due_subscriptions_pool(pool, user_id=user_id)
            except (DatabaseError, ValueError):
                # Answers still come from the approved ledger; only not-yet-billed cycles
                # are missing, so the question is answered and the failure is logged.
                logger.exception("Could not bill due subscription cycles for user %s.", user_id)
        plan = state["plan"]
        if plan.action is not None:
            try:
                action_reply = resolve_action_plan(
                    pool,
                    plan.action,
                    state["month"],
                    start_date=state.get("start_date"),
                    end_date=state.get("end_date"),
                    history=state.get("history"),
                    currency=settings.currency,
                    user_id=user_id,
                )
            except (ValueError, OverflowError) as exc:
                action_reply = {
                    "answer": f"I could not prepare that action: {exc}",
                    "citations": [],
                    "summary": None,
                    "proposed_actions": [],
                    "subscriptions_overview": None,
                }
            return {
                "summary": None,
                "subscriptions_overview": None,
                "passages": [],
                "context_snapshot": None,
                "all_time_snapshot": None,
                "action_reply": action_reply,
            }

        # Fallback deterministic planner ONLY if the LLM did not call propose_ledger_action.
        if (
            settings.llm_provider != "fixture"
            and not _is_casual_chat(state["question"], state.get("history"))
            and not _is_general_finance_advice(state["question"])
        ):
            try:
                fallback = plan_proposed_action(
                    pool,
                    state["question"],
                    state["month"],
                    start_date=state.get("start_date"),
                    end_date=state.get("end_date"),
                    history=state.get("history"),
                    currency=settings.currency,
                    user_id=user_id,
                )
            except (DatabaseError, ValueError, ArithmeticError):
                logger.exception("The deterministic action planner failed for user %s.", user_id)
                trace_event(settings, "ask.fallback_planner", {"outcome": "fallback_error"})
                fallback = None
            if fallback is not None and (
                fallback.get("proposed_actions") or not state.get("had_tool_calls")
            ):
                return {
                    "summary": None,
                    "subscriptions_overview": None,
                    "passages": [],
                    "context_snapshot": None,
                    "all_time_snapshot": None,
                    "action_reply": fallback,
                }

        summary = None
        summary_filters = None
        subscriptions_overview = None
        passages = []
        if plan.summary is not None:
            question_text = state["question"]
            explicit_month = month_from_question(question_text, state["month"])
            explicit_current_month = bool(_EXPLICIT_CURRENT_MONTH_RE.search(question_text))
            has_explicit_month = explicit_month is not None or explicit_current_month
            asks_all_time_phrase = bool(_ALL_TIME_PHRASE_RE.search(question_text)) or (
                _asks_multiple_months(question_text, state["month"])
            )
            asks_category_or_vendor = bool(
                _requested_categories(plan.summary) or _asks_about_vendor(question_text)
            )
            start_d = state.get("start_date")
            end_d = state.get("end_date")
            has_custom_range = start_d is not None and end_d is not None
            # Vendor and category filters run in SQL, so the totals the model quotes already
            # cover exactly what was asked and it never adds up entries itself.
            summary_filters = {
                "category": plan.summary.category,
                "categories": plan.summary.categories,
                "vendor": _extract_vendor_query(question_text),
            }
            scope = {"currency": settings.currency, "user_id": user_id, **summary_filters}

            try:
                with observe(settings, "summarize_ledger"):
                    if explicit_month is not None:
                        summary = summarize(pool, explicit_month, **scope)
                    elif explicit_current_month:
                        summary = summarize(pool, state["month"], **scope)
                    elif has_custom_range and not asks_all_time_phrase:
                        summary = summarize_range(pool, start_d, end_d, **scope)
                    elif (
                        plan.summary.scope == "all_time"
                        or asks_all_time_phrase
                        or asks_category_or_vendor
                    ):
                        summary = summarize_all_time(pool, **scope)
                    else:
                        target_month = plan.summary.month or state["month"]
                        summary = summarize(pool, target_month, **scope)
                        if (
                            target_month == state["month"]
                            and not _summary_has_activity(summary)
                            and not has_explicit_month
                            and settings.llm_provider != "fixture"
                        ):
                            all_time_summary = summarize_all_time(pool, **scope)
                            if _summary_has_activity(all_time_summary):
                                summary = all_time_summary
            except ValueError as exc:
                if "unsupported currency" in str(exc).lower():
                    return {
                        "summary": None,
                        "summary_filters": None,
                        "subscriptions_overview": None,
                        "passages": [],
                        "context_snapshot": None,
                        "all_time_snapshot": None,
                        "action_reply": {
                            "answer": (
                                f"I couldn't calculate ledger totals because a stored record uses an "
                                f"{exc}. Update that entry's currency to a supported currency and try again."
                            ),
                            "citations": [],
                            "summary": None,
                            "proposed_actions": [],
                            "subscriptions_overview": None,
                        },
                    }
                raise
        if summary is not None:
            summary = _filter_summary_for_question(summary, state["question"])
            summary = _prioritize_vendor_entries(summary, state["question"])
        if plan.subscriptions is not None or _SUBSCRIPTION_QUERY_RE.search(state["question"]):
            sub_status = (
                plan.subscriptions.status
                if plan.subscriptions is not None and plan.subscriptions.status is not None
                else _infer_subscription_status(state["question"])
            )
            sub_query = plan.subscriptions.query if plan.subscriptions is not None else None
            with observe(settings, "list_subscriptions"):
                subscriptions_overview = _fetch_subscriptions_overview(
                    pool,
                    currency=settings.currency,
                    status=sub_status,
                    query=sub_query,
                    user_id=user_id,
                )
        if plan.search is not None:
            with observe(settings, "search_documents"):
                passages = search_documents(pool, plan.search.query, embedder, user_id=user_id)
        return {
            "summary": summary,
            "summary_filters": summary_filters,
            "subscriptions_overview": subscriptions_overview,
            "passages": passages,
            "context_snapshot": None,
            "all_time_snapshot": None,
        }

    def compose(state: State) -> dict:
        if state.get("action_reply") is not None:
            return {"result": state["action_reply"]}
        summary = state["summary"]
        model_summary = _summary_for_model(summary, state.get("summary_filters"))
        subscriptions_overview = state.get("subscriptions_overview")
        passages = state["passages"]
        context_snapshot = state.get("context_snapshot")
        all_time_snapshot = state.get("all_time_snapshot")
        is_casual = bool(state.get("casual"))
        citations = []
        effective_period_label = (
            (summary.get("range_label") or _month_label(summary.get("month")))
            if summary is not None
            else state.get("period_label")
        ) or state.get("period_label")

        if not passages:
            raw_answer = _call_converse(
                provider,
                state["question"],
                history=state.get("history"),
                summary=model_summary,
                period_label=effective_period_label,
                context_snapshot=context_snapshot,
                all_time_snapshot=all_time_snapshot,
                is_casual=is_casual,
                subscriptions_overview=subscriptions_overview,
            )
            answer = _strip_spoofed_action_markers(raw_answer) or (
                "Here are the approved totals for the requested period."
                if summary is not None
                else "I couldn't find a matching source in your documents."
            )
        else:
            numbered = [
                {"number": number, **passage} for number, passage in enumerate(passages, start=1)
            ]
            narrative = _call_answer(
                provider,
                state["question"],
                numbered,
                summary is not None,
                history=state.get("history"),
                period_label=effective_period_label,
                summary=model_summary,
                subscriptions_overview=subscriptions_overview,
            )
            clean_narrative_answer = _strip_spoofed_action_markers(narrative.answer)
            citation_numbers = list(narrative.citations)
            if not citation_numbers:
                citation_numbers = [
                    int(token) for token in re.findall(r"\[(\d+)\]", clean_narrative_answer)
                ]
            citations = [
                passages[number - 1]
                for number in dict.fromkeys(citation_numbers)
                if 1 <= number <= len(passages)
            ]
            if citations and clean_narrative_answer:
                answer = clean_narrative_answer
            elif summary is not None or subscriptions_overview is not None:
                if not narrative.citations and clean_narrative_answer:
                    answer = clean_narrative_answer
                elif subscriptions_overview is not None and summary is None:
                    answer = "Here is your verified recurring subscriptions overview."
                else:
                    answer = "Here are the approved totals. I couldn't verify a document explanation."
            else:
                answer = "I couldn't verify an answer from the matching documents."
        return {
            "result": {
                "answer": answer,
                "citations": citations,
                "summary": summary,
                "proposed_actions": [],
                "subscriptions_overview": subscriptions_overview,
            }
        }

    workflow = StateGraph(State)
    workflow.add_node("plan", plan)
    workflow.add_node("use_tools", use_tools)
    workflow.add_node("compose", compose)
    workflow.add_edge(START, "plan")
    workflow.add_edge("plan", "use_tools")
    workflow.add_edge("use_tools", "compose")
    workflow.add_edge("compose", END)

    with observe(settings, "answer_question", {"provider": settings.llm_provider}):
        result: dict[str, Any] = workflow.compile().invoke(
            {
                "question": clean_question,
                "month": resolved_month,
                "start_date": start_date,
                "end_date": end_date,
                "history": clean_history,
                "period_label": active_period_label,
            }
        )
    return result["result"]
