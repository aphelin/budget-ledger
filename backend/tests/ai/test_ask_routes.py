"""The ask graph: which route answers each question, vendor filters grounded in real
counterparties, and nodes that run on their own with an explicit context."""

from contextlib import nullcontext
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from langgraph.runtime import Runtime

from ledger import ask
from ledger.actions import matchers
from ledger.config import Settings
from ledger.providers import FixtureEmbedder, FixtureProvider, Narrative, ToolCall
from tests.ai.fakes import USER_ID, ScriptedLLM, empty_pool
from tests.core.test_money_summary import emulate_summary_totals

SETTINGS = Settings(_env_file=None, currency="USD")


def _row(counterparty: str, category: str, amount: str, day: date) -> dict:
    return {
        "id": uuid4(),
        "document_id": uuid4(),
        "direction": "expense",
        "status": "paid",
        "counterparty": counterparty,
        "reference": None,
        "description": f"{category} at {counterparty}",
        "category": category,
        "amount": Decimal(amount),
        "currency": "USD",
        "issued_on": day,
        "paid_on": day,
        "evidence": None,
    }


ROWS = [
    _row("Shell Station", "fuel", "40.00", date(2026, 3, 2)),
    _row("Shell Station", "fuel", "25.50", date(2026, 5, 9)),
    _row("Carrefour", "groceries", "80.00", date(2026, 4, 3)),
    _row("Netflix", "streaming", "15.99", date(2026, 4, 5)),
]


def _ledger_pool(rows: list[dict] = ROWS) -> SimpleNamespace:
    """A pool over ``rows`` that answers the vendor lookup and the summary statements."""

    def execute(sql, params=None):
        if "DISTINCT counterparty" in sql:
            names = sorted({row["counterparty"] for row in rows})
            return SimpleNamespace(fetchall=lambda: [{"counterparty": name} for name in names])
        if not isinstance(params, dict):
            return SimpleNamespace(fetchall=lambda: [], fetchone=lambda: None)
        if (totals := emulate_summary_totals(sql, params, rows)) is not None:
            return SimpleNamespace(fetchall=lambda: totals)
        vendor = params.get("vendor")
        start, end = params.get("start", date.min), params.get("end", date.max)
        matched = [
            row
            for row in rows
            if (vendor is None or vendor in row["counterparty"].lower())
            and start <= row["paid_on"] <= end
        ]
        return SimpleNamespace(fetchall=lambda: matched)

    return SimpleNamespace(connection=lambda: nullcontext(SimpleNamespace(execute=execute)))


def _ask(question: str, provider=None, pool=None, **kwargs) -> dict:
    return ask.answer_question(
        pool or _ledger_pool(),
        SETTINGS,
        provider or FixtureProvider(),
        FixtureEmbedder(),
        question,
        "2026-12",
        user_id=USER_ID,
        **kwargs,
    )


class _SummaryModel(ScriptedLLM):
    def __init__(self, arguments: dict) -> None:
        super().__init__()
        self.arguments = arguments

    def choose_tools(
        self, question, month, tools, *, history=None, period_label=None, categories=None
    ):
        return [ToolCall("summarize_ledger", self.arguments)]

    def structured(self, schema, system, text):
        return Narrative(answer="Done.", citations=[])


class _NoToolModel(ScriptedLLM):
    def structured(self, schema, system, text):
        return Narrative(answer="Hello there.", citations=[])


COMMON_WORD_ROWS = [
    _row("Best Buy", "shopping", "200.00", date(2026, 12, 3)),
    _row("Target", "groceries", "50.00", date(2026, 12, 5)),
    _row("Whole Foods Market", "groceries", "30.00", date(2026, 12, 7)),
    _row("Chase Bank", "services", "20.00", date(2026, 12, 9)),
]
COMMON_WORD_QUESTIONS = [
    "What was my best month?",
    "Am I on target with spending this month?",
    "How much did I spend on the whole?",
    "Can I chase the unpaid invoice?",
]


@pytest.fixture
def sql_vendors(monkeypatch) -> list:
    """The vendor filter of every ledger summary the ask graph reads."""
    seen: list = []
    for name in ("summarize", "summarize_range", "summarize_all_time"):

        def spy(*args, _real=getattr(ask, name), **kwargs):
            seen.append(kwargs.get("vendor"))
            return _real(*args, **kwargs)

        monkeypatch.setattr(ask, name, spy)
    return seen


@pytest.mark.parametrize(
    ("question", "expenses"),
    [
        ("How much did I pay overall?", "161.49"),
        ("How much did I pay altogether?", "161.49"),
        ("How much did I pay twice?", "161.49"),
        ("How much did I pay Wolt recently?", "161.49"),
        ("How much did I spend at restaurants?", "161.49"),
    ],
)
def test_words_that_name_no_counterparty_never_zero_the_totals(question, expenses):
    model = _SummaryModel({"scope": "all_time", "month": None, "vendor": None})

    reply = _ask(question, model)

    assert reply["summary"]["expenses"] == expenses


@pytest.mark.parametrize(
    "question",
    [
        "How much did I spend at Shell since March?",
        "How much did I spend at Shell gas station?",
        "How much did I pay Carrefour supermarket?",
    ],
)
def test_a_model_call_without_a_vendor_is_never_filtered_by_the_question(question, sql_vendors):
    model = _SummaryModel({"scope": "all_time", "month": None, "vendor": None})

    reply = _ask(question, model)

    assert reply["summary"]["expenses"] == "161.49"
    assert sql_vendors == [None]


@pytest.mark.parametrize("question", COMMON_WORD_QUESTIONS)
@pytest.mark.parametrize(
    "provider",
    [
        lambda: _SummaryModel({"scope": "all_time", "month": None, "vendor": None}),
        FixtureProvider,
        _NoToolModel,
    ],
    ids=["model", "fixture", "heuristic"],
)
def test_a_common_word_that_starts_a_counterparty_never_filters_the_totals(
    question, provider, sql_vendors, monkeypatch
):
    monkeypatch.setattr(ask, "search_documents", Mock(return_value=[]))

    reply = _ask(question, provider(), pool=_ledger_pool(COMMON_WORD_ROWS))

    assert set(sql_vendors) <= {None}
    assert bool(sql_vendors) is (reply["route"] != "casual")


@pytest.mark.parametrize("question", COMMON_WORD_QUESTIONS)
@pytest.mark.parametrize("from_question", [False, True])
def test_choose_vendor_never_reads_a_common_word_as_a_counterparty(question, from_question):
    names = [row["counterparty"] for row in COMMON_WORD_ROWS]

    choice = ask.choose_vendor(None, question, [], names, from_question=from_question)

    assert (choice.name, choice.unmatched) == (None, None)


@pytest.mark.parametrize(
    ("question", "expenses", "vendor"),
    [
        ("How much did I spend at Carrefour supermarket?", "80.00", "carrefour"),
        ("How much did I spend at Shell gas station?", "65.50", "shell station"),
        ("How much did I spend with netflix?", "15.99", "netflix"),
        ("How much did I spend at Shell since March?", "161.49", None),
    ],
)
def test_without_a_tool_call_only_a_full_counterparty_name_filters_the_totals(
    question, expenses, vendor, sql_vendors, monkeypatch
):
    monkeypatch.setattr(ask, "search_documents", Mock(return_value=[]))

    reply = _ask(question, _NoToolModel())

    assert reply["route"] == "heuristic_tools"
    assert reply["summary"]["expenses"] == expenses
    assert sql_vendors[-1] == vendor


@pytest.mark.parametrize(
    ("question", "expenses"),
    [
        ("How much did I pay overall?", "161.49"),
        ("How much did I spend at restaurants?", "161.49"),
        ("How much did I spend at Shell since March?", "65.50"),
        ("How much did I spend at Shell gas station?", "65.50"),
        ("how much did I spend at shell gas station?", "65.50"),
        ("How much did I spend with my card at Shell?", "65.50"),
    ],
)
def test_the_fixture_model_filters_only_on_real_vendors(question, expenses):
    reply = _ask(question)

    assert reply["summary"]["expenses"] == expenses


@pytest.mark.parametrize(
    ("model_vendor", "expenses"),
    [
        ("Shell gas station", "65.50"),
        ("SHELL", "65.50"),
        ("overall", "161.49"),
        ("Shell Garage", "161.49"),
        ("Lidl", None),
    ],
)
def test_the_models_vendor_is_matched_against_real_counterparties(model_vendor, expenses):
    question = f"How much did I spend at {model_vendor}?"
    model = _SummaryModel({"scope": "all_time", "month": None, "vendor": model_vendor})

    reply = _ask(question, model)

    if expenses is None:
        assert reply["summary"] is None
        assert reply["answer"] == f'There are no entries from "{model_vendor}" in your ledger.'
    else:
        assert reply["summary"]["expenses"] == expenses


def test_a_model_vendor_naming_two_counterparties_filters_neither():
    model = _SummaryModel({"scope": "all_time", "month": None, "vendor": "Shell and Carrefour"})

    reply = _ask("How much did I spend at Shell and Carrefour?", model)

    assert reply["summary"]["expenses"] == "161.49"


def test_a_vendor_the_question_never_names_is_ignored():
    model = _SummaryModel({"scope": "all_time", "month": None, "vendor": "Netflix"})

    reply = _ask("How much did I spend in total?", model)

    assert reply["summary"]["expenses"] == "161.49"


@pytest.mark.parametrize(
    ("model_vendor", "vendor"),
    [("McDonald", "mcdonald"), ("McDonald's", "mcdonalds"), ("mcdonalds", "mcdonalds")],
)
def test_a_model_vendor_matches_what_the_sql_filter_matches(model_vendor, vendor):
    question = f"How much did I spend at {model_vendor}?"

    choice = ask.choose_vendor(model_vendor, question, [], ["McDonalds", "Shell Station"])

    assert (choice.name, choice.unmatched) == (vendor, None)


def test_a_vendor_written_with_an_apostrophe_filters_the_stored_name():
    rows = [*ROWS, _row("McDonalds", "dining", "12.40", date(2026, 4, 8))]
    model = _SummaryModel({"scope": "all_time", "month": None, "vendor": "McDonald's"})

    reply = _ask("How much did I spend at McDonald's?", model, pool=_ledger_pool(rows))

    assert reply["summary"]["expenses"] == "12.40"


def test_an_uncertain_vendor_match_falls_back_to_unfiltered_totals():
    choice = ask.choose_vendor(
        "Shell Garage", "How much did I spend at Shell Garage?", [], ["Shell Station"]
    )

    assert (choice.name, choice.unmatched) == (None, None)
    assert choice.named == ("shell station",)


@pytest.mark.parametrize(
    ("question", "vendor"),
    [("How much did I spend at Lidl?", "Lidl"), ("how much did I spend at lidl?", "lidl")],
)
def test_an_unknown_vendor_gets_an_honest_answer_from_the_fixture_model_too(question, vendor):
    reply = _ask(question)

    assert reply["route"] == "model_tools"
    assert reply["summary"] is None
    assert reply["answer"] == f'There are no entries from "{vendor}" in your ledger.'


SPOTIFY = {
    "id": str(uuid4()),
    "counterparty": "Spotify",
    "description": "Premium",
    "status": "active",
    "amount": "11.99",
    "currency": "USD",
    "cadence_unit": "month",
    "cadence_interval": 1,
    "billing_day": 4,
    "billing_month": None,
    "next_charge_on": "2027-01-04",
    "last_charged_on": None,
    "end_on": None,
}


class _TwoToolModel(ScriptedLLM):
    def __init__(self, *calls: ToolCall, answer: str, citations: list[int]) -> None:
        super().__init__()
        self.calls = list(calls)
        self.reply = Narrative(answer=answer, citations=citations)

    def choose_tools(
        self, question, month, tools, *, history=None, period_label=None, categories=None
    ):
        return self.calls

    def structured(self, schema, system, text):
        return self.reply


def test_an_unknown_vendor_still_runs_the_subscription_lookup_the_model_chose(monkeypatch):
    overview = {"summary": {"currency": "USD", "active_count": 1}, "subscriptions": [SPOTIFY]}
    list_subscriptions = Mock(return_value=overview)
    monkeypatch.setattr(ask, "list_subscriptions", list_subscriptions)
    model = _TwoToolModel(
        ToolCall("summarize_ledger", {"scope": "all_time", "month": None, "vendor": "Spotify"}),
        ToolCall("list_subscriptions", {"status": None, "query": "Spotify"}),
        answer="Spotify renews on 2027-01-04 for USD 11.99.",
        citations=[],
    )

    reply = _ask("How much have I paid Spotify and when does it renew?", model)

    assert reply["route"] == "model_tools"
    assert reply["summary"] is None
    assert reply["subscriptions_overview"]["subscriptions"][0]["counterparty"] == "Spotify"
    assert list_subscriptions.call_args.kwargs["query"] == "Spotify"
    assert reply["answer"] == (
        'There are no entries from "Spotify" in your ledger. '
        "Spotify renews on 2027-01-04 for USD 11.99."
    )


def test_an_unknown_vendor_still_runs_the_document_search_the_model_chose(monkeypatch):
    receipt = {
        "document_id": str(uuid4()),
        "filename": "lidl.pdf",
        "label": "page 1",
        "excerpt": "LIDL total EUR 23.10",
    }
    search = Mock(return_value=[receipt])
    monkeypatch.setattr(ask, "search_documents", search)
    model = _TwoToolModel(
        ToolCall("summarize_ledger", {"scope": "all_time", "month": None, "vendor": "Lidl"}),
        ToolCall("search_documents", {"query": "Lidl receipt"}),
        answer="Your Lidl receipt totals EUR 23.10 [1].",
        citations=[1],
    )

    reply = _ask("Find my Lidl receipt and how much I spent at Lidl", model)

    assert search.call_args.args[1] == "Lidl receipt"
    assert reply["summary"] is None
    assert reply["citations"] == [receipt]
    assert reply["answer"] == (
        'There are no entries from "Lidl" in your ledger. Your Lidl receipt totals EUR 23.10 [1].'
    )


def test_a_known_vendor_without_entries_in_the_period_is_named_in_the_fixture_answer():
    reply = _ask("How much did I spend at Netflix in May 2026?")

    assert reply["summary"]["expenses"] == "0.00"
    assert reply["answer"] == 'There are no approved entries from "netflix" for May 2026.'


def _history_with_adobe() -> list[dict]:
    return [
        {"role": "user", "content": "Show my open bills"},
        {"role": "assistant", "content": "Adobe (USD 84.99) is open."},
    ]


ADOBE = {
    "id": str(uuid4()),
    "document_id": str(uuid4()),
    "counterparty": "Adobe",
    "reference": "ADB-1",
    "direction": "expense",
    "status": "open",
    "category": "software",
    "amount": "84.99",
    "currency": "USD",
    "base_amount": "84.99",
    "base_currency": "USD",
    "issued_on": "2026-12-03",
    "paid_on": None,
    "description": "Creative Cloud",
    "evidence": None,
}


@pytest.fixture
def adobe_ledger(monkeypatch):
    summary = {"month": "2026-12", "end_date": "2026-12-31", "currency": "USD", "entries": [ADOBE]}
    for name in ("summarize", "summarize_range", "summarize_all_time"):
        monkeypatch.setattr(matchers, name, Mock(return_value=summary))


CREATE_COFFEE = {"action_type": "create_entry", "counterparty": "Blue Bottle", "amount": "4.50"}


class _SpyModel(_NoToolModel):
    def __init__(self, calls: list[ToolCall]) -> None:
        super().__init__()
        self.calls = calls
        self.asked = 0

    def choose_tools(
        self, question, month, tools, *, history=None, period_label=None, categories=None
    ):
        self.asked += 1
        return self.calls


@pytest.mark.parametrize(
    ("question", "calls", "route", "model_asked"),
    [
        ("hey", [], "casual", False),
        ("what is the 50/30/20 rule?", [], "casual", True),
        ("Mark Adobe as paid", [], "parser_action", False),
        (
            "Add coffee 4.50 USD at Blue Bottle",
            [ToolCall("propose_ledger_action", CREATE_COFFEE)],
            "model_action",
            True,
        ),
        ("Add coffee 4.50 USD at Blue Bottle", [], "parser_fallback", True),
        ("Mark Zeta Corp as paid", [], "parser_fallback", True),
        (
            "How much did I spend?",
            [ToolCall("summarize_ledger", {"month": None, "scope": "all_time"})],
            "model_tools",
            True,
        ),
        ("How much did I spend?", [], "heuristic_tools", True),
        ("How much did I spend?", [ToolCall("delete_everything", {})], "heuristic_tools", True),
    ],
)
def test_every_answer_records_the_route_that_produced_it(
    adobe_ledger, monkeypatch, question, calls, route, model_asked
):
    traced: list[dict] = []
    monkeypatch.setattr(ask, "trace_event", lambda _settings, name, data: traced.append(data))
    monkeypatch.setattr(ask, "search_documents", Mock(return_value=[]))
    model = _SpyModel(calls)

    reply = _ask(question, model, pool=empty_pool(), history=_history_with_adobe())

    assert reply["route"] == route
    assert traced == [{"provider": SETTINGS.llm_provider, "route": route}]
    assert bool(model.asked) is model_asked


def test_a_command_the_model_answers_with_read_tools_stays_a_read(adobe_ledger, monkeypatch):
    monkeypatch.setattr(ask, "summarize_all_time", Mock(return_value={"currency": "USD"}))
    model = _SpyModel([ToolCall("summarize_ledger", {"scope": "all_time", "month": None})])

    reply = _ask("Add coffee 4.50 USD at Blue Bottle", model, pool=empty_pool())

    assert reply["route"] == "model_tools"
    assert reply["proposed_actions"] == []


def test_choose_tools_receives_the_users_category_taxonomy(monkeypatch):
    monkeypatch.setattr(ask, "search_documents", Mock(return_value=[]))
    taxonomy = [
        {
            "id": "coffee",
            "label": "Coffee",
            "group": "expense",
            "tone": "cat-tone-amber",
            "icon": "cup",
            "subcategories": [{"id": "beans", "label": "Beans"}],
        }
    ]

    def execute(sql, params=None):
        rows = [{"taxonomy": taxonomy}] if "FROM user_categories" in sql else []
        return SimpleNamespace(fetchall=lambda: rows, fetchone=lambda: rows[0] if rows else None)

    seen: list = []

    class TaxonomySpy(_NoToolModel):
        def choose_tools(
            self, question, month, tools, *, history=None, period_label=None, categories=None
        ):
            seen.append(categories)
            return []

    pool = SimpleNamespace(connection=lambda: nullcontext(SimpleNamespace(execute=execute)))
    _ask("How much did I spend on coffee?", TaxonomySpy(), pool=pool)

    assert seen == [("coffee", "beans")]


def test_the_graph_is_compiled_once_with_a_branch_per_route():
    graph = ask.ASK_GRAPH.get_graph()
    edges = {(edge.source, edge.target) for edge in graph.edges}

    assert {("classify", "compose"), ("classify", "plan"), ("classify", "__end__")} <= edges
    assert {("plan", "act"), ("plan", "retrieve"), ("plan", "compose")} <= edges
    assert ("plan", "__end__") in edges
    assert {("retrieve", "compose"), ("retrieve", "__end__"), ("act", "__end__")} <= edges


def test_nodes_run_on_their_own_with_an_explicit_context(monkeypatch):
    context = ask.AskContext(empty_pool(), SETTINGS, FixtureProvider(), FixtureEmbedder(), USER_ID)
    runtime = Runtime(context=context)
    state = {"question": "hey", "month": "2026-12", "history": []}

    assert ask.classify(state, runtime) == {"route": "casual"}
    assert ask._after_classify({**state, "route": "casual"}) == "compose"

    question = {"question": "How much did I spend on fuel?", "month": "2026-12", "history": []}
    planned = ask.plan(question, runtime)
    assert planned["route"] == "model_tools"
    assert planned["plan"].summary == ask.SummaryArgs(category="fuel", month="2026-12")
    assert ask._after_plan({**question, **planned}) == "retrieve"
