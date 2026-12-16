"""Copilot questions and commands as a LangGraph: route the question, run the validated tools,
then compose an answer grounded in SQL totals and cited documents.

Each answer records the route that produced it, in the trace (``ask.route``) and in the reply
(``route``), so the eval set can measure how often each path answers:

1. ``casual``: small talk, thanks or general finance advice. No ledger data is read for it or
   sent to the model.
2. ``parser_action``: a command on existing records or budgets ("Mark Adobe as paid", "Cancel
   Netflix") that the deterministic parser resolves into proposals. The model is not asked,
   and the user still confirms every change. New entries and new subscriptions are free text,
   so the model drafts them first.
3. ``model_action``: the model called ``propose_ledger_action``. Its arguments are validated
   and resolved against the ledger.
4. ``model_tools``: the model called read-only tools, and they run as chosen.
5. ``parser_fallback``: the model called no valid tool, and the parser read the text as a
   command. Its proposals, or its reply ("I couldn't find an open entry ..."), answer.
6. ``heuristic_tools``: the model called no valid tool, so the read-only tools come from the
   question's wording.

The model's tool arguments are checked against what the question says:

- A period the question names (a month, "this month", an all-time phrase) or the selected
  date range decides the summary period. The model's month or scope applies otherwise.
- The model's categories are kept when the question names them. Only when the model passes
  none do the categories the question names fill the gap.
- The vendor filter is the model's vendor when the question names it, matched against the
  user's real counterparties the way the SQL filter matches. A model call without a vendor is
  never filtered. Only ``heuristic_tools`` reads the vendor from the question, and only a
  counterparty named in full after "at", "from", "with", "to", "pay" or "paid". A model vendor
  that matches no counterparty gets "no entries" instead of a zero total, alongside whatever
  else the model asked for.

Answering never bills subscriptions. The API bills due cycles at startup, every 15 minutes and
when the dashboard loads, and a cycle that is due but not billed yet is shown as billed.
"""

import json
import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any, Literal, TypedDict
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from psycopg import Error as DatabaseError
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from ledger.actions import (
    ActionPlanArgs,
    normalize_action_plan_args,
    plan_proposed_action,
    resolve_action_plan,
)
from ledger.cadence import next_occurrence
from ledger.categorize import ALL_CATEGORIES, taxonomy_category_ids
from ledger.config import Settings
from ledger.db import (
    format_range_label,
    get_user_categories,
    summarize,
    summarize_all_time,
    summarize_range,
)
from ledger.fx import quantize_money
from ledger.providers import Embedder, ModelProvider, Tool, ToolCall
from ledger.schemas import ledger_today
from ledger.search import Hit, references_from_query, search_documents
from ledger.subscriptions import list_subscriptions
from ledger.tracing import observe, trace_event

logger = logging.getLogger(__name__)

Route = Literal[
    "casual",
    "parser_action",
    "model_action",
    "model_tools",
    "parser_fallback",
    "heuristic_tools",
]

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
Vendor = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Month = Annotated[str, StringConstraints(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]
_MAX_SUMMARY_CATEGORIES = 8
_MAX_VENDOR_CHARS = 80


class SummaryArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    month: Month | None = None
    category: Category | None = None
    categories: (
        Annotated[list[Category], Field(min_length=2, max_length=_MAX_SUMMARY_CATEGORIES)] | None
    ) = None
    scope: Literal["month", "all_time"] | None = None
    vendor: Vendor | None = None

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
            "or categories (with category=null) when the user names several categories. Pass "
            "vendor only when the user asks about one merchant or counterparty, as written."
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
    # No tool call was valid, so the tools were inferred from the question.
    inferred: bool = False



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


def _is_casual_chat(question: str) -> bool:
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


_VENDOR_WORD_RE = re.compile(r"\b(?:vendors?|merchants?|counterpart(?:y|ies))\b", re.IGNORECASE)
_COUNTERPARTIES_SQL = """
SELECT DISTINCT counterparty
FROM entries
WHERE user_id = %s AND counterparty IS NOT NULL AND counterparty <> ''
"""
# Words that start many counterparty names without naming one ("The Home Depot", "Total
# Energies", "May Bakery"), kinds of place ("at restaurants"), and category names, which the
# category filter covers instead.
_NOT_NAME_WORDS = frozenset(
    {
        *"""a about after all also am an and any are as at be been before between both but by
        can could did do does during each else ever every for from had has have how i if in
        into is it its last me more most much my next no not of on once only or our over per
        same since so some such than that the their them then there these they this those
        through to too under until up us was we were what when where which while who why will
        with within without would you your spend spent spending pay paid paying cost costs
        total totals money cash expense expenses income bill bills charge charges payment
        payments entry entries transaction transactions amount overall altogether monthly
        yearly twice recently today yesterday week year month rent tax taxes fee fees debt
        debts item items invoice invoices receipt receipts balance balances online already yet
        via using open unpaid settled pending home work least first date time full part jan feb
        mar apr jun jul aug sep sept oct nov dec monday tuesday wednesday thursday friday
        saturday sunday weekend q1 q2 q3 q4 restaurant restaurants cafe cafes bar bars shop
        shops store stores supermarket supermarkets""".split(),
        *MONTH_NUMBERS,
        *_CATEGORY_QUERY_ALIASES,
        *(word for name in _QUERYABLE_CATEGORIES for word in name.split("_")),
    }
)
# Words after which a question names who was paid: "spend at Carrefour", "pay Shell Station".
_VENDOR_PREPOSITIONS = frozenset({"at", "from", "with", "to", "pay", "paid"})


@dataclass(frozen=True)
class VendorChoice:
    """The SQL counterparty filter for a summary, the counterparties whose entries go first,
    and a model vendor that matches no counterparty at all."""

    name: str | None = None
    named: tuple[str, ...] = ()
    unmatched: str | None = None


def _user_counterparties(pool: ConnectionPool, user_id: UUID) -> list[str]:
    with pool.connection() as connection:
        rows = connection.execute(_COUNTERPARTIES_SQL, (user_id,)).fetchall()
    return [str(row["counterparty"]) for row in rows]


def _words(text: str) -> list[str]:
    """Casefolded words with apostrophes dropped, so "McDonald's" reads as "mcdonalds"."""
    return re.findall(r"\w+", re.sub(r"['’`]", "", text.casefold()))


def _name_words(words: Sequence[str], ignore: frozenset[str]) -> list[str]:
    return [
        word
        for word in words
        if word not in _NOT_NAME_WORDS and word not in ignore and not word.isdigit()
    ]


def _has_name_word(words: Sequence[str], ignore: frozenset[str]) -> bool:
    return bool(_name_words(words, ignore))


def _without_nested(names: set[str]) -> list[str]:
    """Drop each name that is part of a longer one, longest first."""
    return sorted(
        (name for name in names if not any(name != other and name in other for other in names)),
        key=lambda name: (-len(name), name),
    )


def _counterparties_named_in(
    text: str, counterparties: Sequence[str], *, ignore: frozenset[str] = frozenset()
) -> list[str]:
    """Return the counterparty name prefixes ``text`` spells out word for word ("shell" for
    "Shell Station"), whose entries go first. Runs made only of ``_NOT_NAME_WORDS`` or
    ``ignore`` never count. These only reorder entries and never filter the totals.
    """
    by_first_word: dict[str, list[tuple[str, list[re.Match[str]]]]] = {}
    for name in counterparties:
        lowered = name.lower()
        if tokens := list(re.finditer(r"\w+", lowered)):
            by_first_word.setdefault(tokens[0].group(), []).append((lowered, tokens))
    words = re.findall(r"\w+", text.lower())
    found: set[str] = set()
    for start, word in enumerate(words):
        for lowered, tokens in by_first_word.get(word, ()):
            size = 0
            while (
                size < len(tokens)
                and start + size < len(words)
                and words[start + size] == tokens[size].group()
            ):
                size += 1
            if _has_name_word(words[start : start + size], ignore):
                found.add(lowered[tokens[0].start() : tokens[size - 1].end()])
    return _without_nested(found)


def _counterparties_after_preposition(question: str, counterparties: Sequence[str]) -> list[str]:
    """Return the counterparties ``question`` names in full right after a vendor preposition.

    A single-word name must follow the preposition ("spend at Carrefour"). A longer name must
    start there and have every one of its words in the rest of the question ("at Shell gas
    station" names "Shell Station", "at Shell" does not).
    """
    words = _words(question)
    found: set[str] = set()
    for name in counterparties:
        name_words = _words(name)
        if not _has_name_word(name_words, frozenset()):
            continue
        for index, word in enumerate(words):
            rest = words[index + 1 :]
            if rest[:1] == ["the"] and name_words[0] != "the":
                rest = rest[1:]
            if (
                word in _VENDOR_PREPOSITIONS
                and rest[:1] == name_words[:1]
                and set(name_words) <= set(rest)
            ):
                found.add(name.lower())
    return _without_nested(found)


def _related(vendor_words: list[str], name_words: list[str], ignore: frozenset[str]) -> bool:
    """True when a vendor and a counterparty share a name word, or one such word starts the
    other ("mcdonald" and "mcdonalds")."""
    return any(
        ours == theirs
        or (
            min(len(ours), len(theirs)) >= 3
            and (ours.startswith(theirs) or theirs.startswith(ours))
        )
        for ours in _name_words(vendor_words, ignore)
        for theirs in _name_words(name_words, ignore)
    )


def _match_model_vendor(
    vendor: str, counterparties: Sequence[str], ignore: frozenset[str]
) -> VendorChoice:
    """Match the model's vendor the way the SQL filter does, as part of a stored name, once
    case, apostrophes and punctuation are set aside. A vendor that only shares a word with a
    counterparty is uncertain, so it reorders entries without filtering the totals."""
    words = _words(vendor)
    phrase = " ".join(words)
    names = {name.lower(): _words(name) for name in counterparties}
    if containing := sorted(name for name, parts in names.items() if phrase in " ".join(parts)):
        # The SQL filter needs text that every matched name contains as stored.
        needle = next(
            (
                text
                for text in (vendor.lower(), *sorted(containing, key=len))
                if all(text in name for name in containing)
            ),
            None,
        )
        return VendorChoice(needle, tuple(containing))
    related = sorted(name for name, parts in names.items() if _related(words, parts, ignore))
    if not related:
        return VendorChoice(unmatched=vendor)
    if len(related) == 1 and set(names[related[0]]) <= set(words):
        return VendorChoice(related[0], (related[0],))
    return VendorChoice(named=tuple(related))


def _contains_words(text: str, phrase: str) -> bool:
    return bool(re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text))


def choose_vendor(
    model_vendor: str | None,
    question: str,
    history: Sequence[dict[str, str]],
    counterparties: Sequence[str],
    *,
    categories: Sequence[str] = (),
    from_question: bool = False,
) -> VendorChoice:
    """Pick the SQL vendor filter for a summary, checked against the user's counterparties.

    The model's vendor counts when the question or an earlier user turn names it. A model call
    without a vendor is never filtered. Only when the tools come from the question itself
    (``from_question``) does a counterparty it names in full after "at", "pay" and the like
    filter the totals; a common word that starts a name ("best", "target") never does.
    """
    ignore = frozenset(word for name in categories for word in _words(name))
    vendor = (model_vendor or "").strip()
    words = _words(vendor)
    if _has_name_word(words, ignore):
        user_turns = [turn["content"] for turn in history if turn.get("role") == "user"]
        asked = " ".join(_words(" ".join([question, *user_turns])))
        if _contains_words(asked, " ".join(words)):
            return _match_model_vendor(vendor, counterparties, ignore)
    named = tuple(_counterparties_named_in(question, counterparties, ignore=ignore))
    if from_question:
        full = _counterparties_after_preposition(question, counterparties)
        if len(full) == 1:
            return VendorChoice(full[0], named or tuple(full))
    return VendorChoice(named=named)


def _prioritize_vendor_entries(summary: dict, names: Sequence[str]) -> dict:
    """Move entries of the counterparties a question names to the front, so the model still
    sees them when a long entry list is shortened for the prompt."""
    entries = summary.get("entries")
    if not names or not isinstance(entries, list) or len(entries) <= 1:
        return summary

    def named(item: object) -> bool:
        counterparty = str(item.get("counterparty") or "").lower() if isinstance(item, dict) else ""
        return any(name in counterparty for name in names)

    first = [item for item in entries if named(item)]
    if not first or len(first) == len(entries):
        return summary
    return {**summary, "entries": [*first, *(item for item in entries if not named(item))]}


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
    normalized = {
        "month": None,
        "category": None,
        "categories": None,
        "scope": None,
        "vendor": None,
        **arguments,
    }
    if isinstance(raw_vendor := normalized.get("vendor"), str):
        vendor = raw_vendor.strip()
        empty = vendor.casefold() in _EMPTY_ARG_TOKENS or vendor.casefold() in _ALL_TIME_ARG_TOKENS
        normalized["vendor"] = None if empty else vendor[:_MAX_VENDOR_CHARS]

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


def _merge_summaries(first: SummaryArgs, second: SummaryArgs) -> tuple[SummaryArgs, bool]:
    """Fold a second summarize_ledger call into the first. Returns the merged arguments and
    whether a call without categories widened them to every category."""
    widened = False
    requested = _requested_categories(first)
    extra = _requested_categories(second)
    merged = first
    if requested and extra:
        merged = _with_categories(first, [*requested, *extra])
    elif requested or extra:
        # One call covers every category, so the combined summary does too.
        merged = _with_categories(first, [])
        widened = True
    if second.scope == "all_time" and merged.scope != "all_time":
        merged = merged.model_copy(update={"scope": "all_time", "month": None})
    if merged.vendor != second.vendor:
        merged = merged.model_copy(update={"vendor": None})
    return merged, widened


def _inferred_tools(
    calls: list[ToolCall], question: str
) -> tuple[SummaryArgs | None, SearchArgs | None, SubscriptionsArgs | None]:
    """Read-only tools inferred from the question when no tool call was valid."""
    summary = search = subscriptions = None
    if not calls and _CONVERSATIONAL_RE.match(question.strip()):
        summary = SummaryArgs()
    elif (
        not calls
        and _SUBSCRIPTION_QUERY_RE.search(question)
        and not _DOC_LOOKUP_RE.search(question)
    ):
        subscriptions = SubscriptionsArgs(status=_infer_subscription_status(question))
    else:
        if not calls and (
            _SPENDING_QUESTION_RE.search(question) or _categories_from_question(question)
        ):
            summary = SummaryArgs()
        search = SearchArgs(query=question[:500])
    return summary, search, subscriptions


def validated_plan(calls: list[ToolCall], question: str) -> Plan:
    """Validate the model's tool calls (at most ``MAX_TOOL_CALLS``) and ground their arguments
    in the question. With no valid call, the read-only tools come from the question."""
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
                    summary, widened = _merge_summaries(summary, args)
                    widened_categories = widened_categories or widened
            elif call.name == "search_documents" and search is None:
                search = SearchArgs.model_validate(call.arguments)
        except (ValidationError, ValueError, OverflowError, TypeError):
            continue
    if action is not None:
        return Plan(None, None, action)
    inferred = summary is None and search is None and subscriptions is None
    if inferred:
        summary, search, subscriptions = _inferred_tools(calls, question)
    if summary is not None and not widened_categories and not _requested_categories(summary):
        # The model passed no category, so the ones the question names restrict the totals.
        # A category the model did choose is kept, even when the question names others.
        if named := _categories_from_question(question):
            summary = _with_categories(summary, named)
    if search is not None:
        # Keep a supplied invoice identifier even if the model's search rewrite omits it.
        query_refs = set(references_from_query(search.query))
        missing = [value for value in references_from_query(question) if value not in query_refs]
        if missing:
            search = SearchArgs(query=" ".join([*missing, search.query])[:500])
    return Plan(summary, search, None, subscriptions, inferred=inferred)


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

@dataclass(frozen=True)
class AskContext:
    """Per-request dependencies, passed to every node as the graph's runtime context."""

    pool: ConnectionPool
    settings: Settings
    provider: ModelProvider
    embedder: Embedder
    user_id: UUID


class State(TypedDict, total=False):
    question: str
    month: str
    start_date: date | None
    end_date: date | None
    history: list[dict[str, str]]
    period_label: str | None
    route: Route
    parser_reply: dict | None
    categories: tuple[str, ...]
    plan: Plan
    summary: dict | None
    summary_filters: dict | None
    vendor_note: str | None
    subscriptions_overview: dict | None
    passages: list[Hit]
    result: dict


def _reply(answer: str) -> dict:
    return {
        "answer": answer,
        "citations": [],
        "summary": None,
        "proposed_actions": [],
        "subscriptions_overview": None,
    }


def _mentions_ledger(question: str, month: str) -> bool:
    return bool(
        _SPENDING_QUESTION_RE.search(question)
        or _DOC_LOOKUP_RE.search(question)
        or _SUBSCRIPTION_QUERY_RE.search(question)
        or _has_invoice_reference(question)
        or month_from_question(question, month) is not None
        or _categories_from_question(question)
    )


def _parse_command(context: AskContext, state: State) -> dict | None:
    try:
        return plan_proposed_action(
            context.pool,
            state["question"],
            state["month"],
            start_date=state.get("start_date"),
            end_date=state.get("end_date"),
            history=state.get("history"),
            currency=context.settings.currency,
            user_id=context.user_id,
        )
    except (DatabaseError, ValueError, ArithmeticError):
        logger.exception("The deterministic command parser failed for user %s.", context.user_id)
        trace_event(context.settings, "ask.command_parser", {"outcome": "parser_error"})
        return None


def _skips_the_model(reply: dict | None) -> bool:
    """True for a parsed command on existing records or budgets. New entries and new
    subscriptions are free text the model drafts better, so they still go to the model."""
    actions = (reply or {}).get("proposed_actions") or []
    return bool(actions) and not any(
        action["action_type"] in {"create_entry", "create_subscription"} for action in actions
    )


def classify(state: State, runtime: Runtime[AskContext]) -> dict:
    """Answer small talk without tools, and commands the parser resolves without the model."""
    context = runtime.context
    question = state["question"]
    if _is_casual_chat(question):
        # Privacy: casual chat never reads the ledger or ships financial data to the model.
        return {"route": "casual"}
    if _is_general_finance_advice(question):
        return {}
    reply = _parse_command(context, state)
    if _skips_the_model(reply):
        return {"route": "parser_action", "result": reply}
    return {"parser_reply": reply}


def plan(state: State, runtime: Runtime[AskContext]) -> dict:
    """Ask the model for tool calls and validate them against the question."""
    context = runtime.context
    question, month = state["question"], state["month"]
    with context.pool.connection() as connection:
        taxonomy, _is_custom = get_user_categories(connection, user_id=context.user_id)
    categories = taxonomy_category_ids(taxonomy)
    calls = context.provider.choose_tools(
        question,
        month,
        TOOLS,
        history=state.get("history"),
        period_label=state.get("period_label"),
        categories=categories,
    )
    chosen = validated_plan(calls, question)
    parser_reply = state.get("parser_reply")
    if chosen.action is not None:
        return {"route": "model_action", "plan": chosen}
    if not chosen.inferred:
        return {"route": "model_tools", "plan": chosen, "categories": categories}
    # The model called no valid tool. A command the parser read answers (after invalid calls,
    # only when it resolved to proposals); otherwise small talk, else tools from the question.
    if parser_reply is not None and (parser_reply.get("proposed_actions") or not calls):
        return {"route": "parser_fallback", "result": parser_reply}
    if not calls and (
        _is_general_finance_advice(question) or not _mentions_ledger(question, month)
    ):
        return {"route": "casual"}
    return {"route": "heuristic_tools", "plan": chosen, "categories": categories}


def act(state: State, runtime: Runtime[AskContext]) -> dict:
    """Resolve the model's proposed action against the ledger into confirmable changes."""
    context = runtime.context
    try:
        reply = resolve_action_plan(
            context.pool,
            state["plan"].action,
            state["month"],
            start_date=state.get("start_date"),
            end_date=state.get("end_date"),
            history=state.get("history"),
            currency=context.settings.currency,
            user_id=context.user_id,
        )
    except (ValueError, OverflowError) as exc:
        reply = _reply(f"I could not prepare that action: {exc}")
    return {"result": reply}


def _period_summary(context: AskContext, state: State, args: SummaryArgs, filters: dict) -> dict:
    """Summarize the period the question names, else the model's, else the selected one."""
    question, month = state["question"], state["month"]
    scope = {"currency": context.settings.currency, "user_id": context.user_id, **filters}
    start, end = state.get("start_date"), state.get("end_date")
    asks_all_time = bool(_ALL_TIME_PHRASE_RE.search(question)) or _asks_multiple_months(
        question, month
    )
    if (explicit_month := month_from_question(question, month)) is not None:
        return summarize(context.pool, explicit_month, **scope)
    if _EXPLICIT_CURRENT_MONTH_RE.search(question):
        return summarize(context.pool, month, **scope)
    if start is not None and end is not None and not asks_all_time:
        return summarize_range(context.pool, start, end, **scope)
    if (
        args.scope == "all_time"
        or asks_all_time
        or any(filters.values())
        or _VENDOR_WORD_RE.search(question)
    ):
        return summarize_all_time(context.pool, **scope)
    target_month = args.month or month
    summary = summarize(context.pool, target_month, **scope)
    if target_month == month and not _summary_has_activity(summary):
        # An empty selected month is answered with the totals that do exist.
        all_time_summary = summarize_all_time(context.pool, **scope)
        if _summary_has_activity(all_time_summary):
            return all_time_summary
    return summary


def _ledger_summary(context: AskContext, state: State, args: SummaryArgs) -> dict:
    """Return the state update for a validated summarize_ledger call."""
    question = state["question"]
    vendor = choose_vendor(
        args.vendor,
        question,
        state.get("history") or [],
        _user_counterparties(context.pool, context.user_id),
        categories=state.get("categories", ALL_CATEGORIES),
        from_question=state["plan"].inferred,
    )
    if vendor.unmatched is not None:
        return {
            "summary": None,
            "summary_filters": None,
            "vendor_note": f'There are no entries from "{vendor.unmatched}" in your ledger.',
        }
    # Vendor and category filters run in SQL, so the totals the model quotes already cover
    # exactly what was asked and it never adds up entries itself.
    filters = {"category": args.category, "categories": args.categories, "vendor": vendor.name}
    try:
        with observe(context.settings, "summarize_ledger"):
            summary = _period_summary(context, state, args, filters)
    except ValueError as exc:
        if "unsupported currency" not in str(exc).lower():
            raise
        return {
            "result": _reply(
                f"I couldn't calculate ledger totals because a stored record uses an {exc}. "
                "Update that entry's currency to a supported currency and try again."
            )
        }
    summary = _filter_summary_for_question(summary, question)
    return {
        "summary": _prioritize_vendor_entries(summary, vendor.named),
        "summary_filters": filters,
    }


def _as_billed(subscription: dict, today: date) -> dict:
    """Show an active plan as the next billing run will leave it: the cycles due by ``today``
    are its last charge, and its next charge is the first date after ``today``."""
    if subscription["status"] != "active":
        return subscription
    due = date.fromisoformat(str(subscription["next_charge_on"]))
    if due > today:
        return subscription
    end_on = subscription.get("end_on")
    end = date.fromisoformat(str(end_on)) if end_on else None
    anchors = [
        subscription[key]
        for key in ("cadence_unit", "cadence_interval", "billing_day", "billing_month")
    ]
    last = subscription.get("last_charged_on")
    try:
        while due <= today and (end is None or due <= end):
            last, due = due.isoformat(), next_occurrence(due, *anchors)
    except ValueError:
        pass  # The schedule ends at the calendar's limit, as it does when billed.
    return {**subscription, "next_charge_on": due.isoformat(), "last_charged_on": last}


def _fetch_subscriptions_overview(
    pool: ConnectionPool,
    *,
    currency: str,
    status: Literal["active", "paused", "cancelled"] | None,
    query: str | None,
    user_id: UUID,
) -> dict | None:
    try:
        overview = list_subscriptions(
            pool, currency=currency, status=status, query=query, user_id=user_id
        )
    except (DatabaseError, ValueError):
        logger.exception("Could not load the subscriptions overview for user %s.", user_id)
        return None
    today = ledger_today()
    return {
        **overview,
        "subscriptions": [_as_billed(item, today) for item in overview.get("subscriptions") or []],
    }


def retrieve(state: State, runtime: Runtime[AskContext]) -> dict:
    """Run the validated read-only tools: ledger totals, subscriptions and document search."""
    context = runtime.context
    chosen = state["plan"]
    question = state["question"]
    wants_subscriptions = chosen.subscriptions is not None or bool(
        _SUBSCRIPTION_QUERY_RE.search(question)
    )
    update: dict[str, Any] = {"subscriptions_overview": None, "passages": []}
    if chosen.summary is not None:
        update |= _ledger_summary(context, state, chosen.summary)
        if "result" in update:
            return update
        if update.get("vendor_note") and not wants_subscriptions and chosen.search is None:
            # No other tool was asked for, so the note is the whole answer.
            return {**update, "result": _reply(update["vendor_note"])}
    if wants_subscriptions:
        status = (
            chosen.subscriptions.status
            if chosen.subscriptions is not None and chosen.subscriptions.status is not None
            else _infer_subscription_status(question)
        )
        with observe(context.settings, "list_subscriptions"):
            update["subscriptions_overview"] = _fetch_subscriptions_overview(
                context.pool,
                currency=context.settings.currency,
                status=status,
                query=chosen.subscriptions.query if chosen.subscriptions is not None else None,
                user_id=context.user_id,
            )
    if chosen.search is not None:
        with observe(context.settings, "search_documents"):
            update["passages"] = search_documents(
                context.pool, chosen.search.query, context.embedder, user_id=context.user_id
            )
    return update


def _cited_answer(
    provider: ModelProvider,
    state: State,
    passages: list[Hit],
    *,
    period_label: str | None,
    summary: dict | None,
    model_summary: dict | None,
    subscriptions_overview: dict | None,
) -> tuple[str, list[Hit]]:
    numbered = [{"number": number, **passage} for number, passage in enumerate(passages, start=1)]
    narrative = provider.answer(
        state["question"],
        numbered,
        summary is not None,
        history=state.get("history"),
        period_label=period_label,
        summary=model_summary,
        subscriptions_overview=subscriptions_overview,
    )
    answer = _strip_spoofed_action_markers(narrative.answer)
    citation_numbers = list(narrative.citations) or [
        int(token) for token in re.findall(r"\[(\d+)\]", answer)
    ]
    citations = [
        passages[number - 1]
        for number in dict.fromkeys(citation_numbers)
        if 1 <= number <= len(passages)
    ]
    if citations and answer:
        return answer, citations
    if summary is None and subscriptions_overview is None:
        return "I couldn't verify an answer from the matching documents.", citations
    if not narrative.citations and answer:
        return answer, citations
    if subscriptions_overview is not None and summary is None:
        return "Here is your verified recurring subscriptions overview.", citations
    return "Here are the approved totals. I couldn't verify a document explanation.", citations


def compose(state: State, runtime: Runtime[AskContext]) -> dict:
    """Phrase the answer from the SQL summary, subscriptions and cited passages."""
    provider = runtime.context.provider
    summary = state.get("summary")
    subscriptions_overview = state.get("subscriptions_overview")
    passages = state.get("passages") or []
    model_summary = _summary_for_model(summary, state.get("summary_filters"))
    period_label = (
        summary.get("range_label") or _month_label(summary.get("month"))
        if summary is not None
        else None
    ) or state.get("period_label")
    if passages:
        answer, citations = _cited_answer(
            provider,
            state,
            passages,
            period_label=period_label,
            summary=summary,
            model_summary=model_summary,
            subscriptions_overview=subscriptions_overview,
        )
    else:
        narrative = provider.converse(
            state["question"],
            history=state.get("history"),
            summary=model_summary,
            period_label=period_label,
            is_casual=state.get("route") == "casual",
            subscriptions_overview=subscriptions_overview,
        )
        citations = []
        answer = _strip_spoofed_action_markers(narrative.answer) or (
            "Here are the approved totals for the requested period."
            if summary is not None
            else "I couldn't find a matching source in your documents."
        )
    if note := state.get("vendor_note"):
        answer = f"{note} {answer}"
    return {
        "result": {
            "answer": answer,
            "citations": citations,
            "summary": summary,
            "proposed_actions": [],
            "subscriptions_overview": subscriptions_overview,
        }
    }


def _after_classify(state: State) -> str:
    if state.get("route") == "casual":
        return "compose"
    return END if "result" in state else "plan"


def _after_plan(state: State) -> str:
    if state["route"] == "casual":
        return "compose"
    if "result" in state:
        return END
    return "act" if state["route"] == "model_action" else "retrieve"


def _after_retrieve(state: State) -> str:
    return END if "result" in state else "compose"


def _build_graph():
    graph = StateGraph(State, context_schema=AskContext)
    graph.add_node("classify", classify)
    graph.add_node("plan", plan)
    graph.add_node("act", act)
    graph.add_node("retrieve", retrieve)
    graph.add_node("compose", compose)
    graph.add_edge(START, "classify")
    graph.add_conditional_edges("classify", _after_classify, ["compose", "plan", END])
    graph.add_conditional_edges("plan", _after_plan, ["compose", "act", "retrieve", END])
    graph.add_edge("act", END)
    graph.add_conditional_edges("retrieve", _after_retrieve, ["compose", END])
    graph.add_edge("compose", END)
    return graph.compile()


ASK_GRAPH = _build_graph()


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
    user_id: UUID,
) -> dict:
    resolved_month = (month or "").strip() or _current_month()
    period_label = (
        format_range_label(start_date, end_date)
        if start_date is not None and end_date is not None
        else _month_label(resolved_month)
    )
    context = AskContext(pool, settings, provider, embedder, user_id)
    with observe(settings, "answer_question", {"provider": settings.llm_provider}):
        final = ASK_GRAPH.invoke(
            {
                "question": question.replace("\x00", "")[:_MAX_QUESTION_CHARS],
                "month": resolved_month,
                "start_date": start_date,
                "end_date": end_date,
                "history": _sanitize_history(history),
                "period_label": period_label,
            },
            context=context,
        )
    route: Route = final["route"]
    trace_event(settings, "ask.route", {"provider": settings.llm_provider, "route": route})
    return {**final["result"], "route": route}
