import json
from contextlib import nullcontext
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from ledger import ask, db, providers, tracing
from ledger.config import Settings
from ledger.providers import FixtureEmbedder, FixtureProvider, Narrative, ToolCall
from ledger.schemas import AskRequest
from tests.ai.fakes import USER_ID, ScriptedLLM, empty_pool
from tests.core.test_money_summary import emulate_summary_totals

SUMMARY = {"month": "2026-05", "expenses": "120.00", "currency": "EUR"}
SOURCE = {
    "document_id": "ed156d2d-0f61-4bf7-b40e-9aa5b1d40be8",
    "filename": "receipt.pdf",
    "label": "Page 2",
    "excerpt": "Annual software subscription.",
}


def test_agent_uses_both_readonly_tools_and_preserves_computed_summary(monkeypatch):
    ledger_tool = Mock(return_value=SUMMARY)
    month_tool = Mock(return_value=SUMMARY)
    doc_tool = Mock(return_value=[SOURCE])
    monkeypatch.setattr(ask, "summarize_all_time", ledger_tool)
    monkeypatch.setattr(ask, "summarize", month_tool)
    monkeypatch.setattr(ask, "search_documents", doc_tool)
    reply = ask.answer_question(
        empty_pool(),
        Settings(_env_file=None),
        FixtureProvider(),
        FixtureEmbedder(),
        "How much did I spend on software, and what was the charge?",
        "2026-05",
        user_id=USER_ID,
    )
    assert reply["summary"] == SUMMARY
    assert reply["citations"] == [SOURCE]
    assert ledger_tool.call_args.kwargs["category"] == "software"
    assert doc_tool.call_count == ledger_tool.call_count == 1
    assert month_tool.call_count == 0


@pytest.mark.parametrize(("question", "expected_month"), [
    ("ok so in november where did I spend some money", "2026-11"),
    ("Where did I spend money in May?", "2026-05"),
    ("How much did I spend in November 2025?", "2025-11"),
    ("How much did I spend in 2025-12?", "2025-12"),
    ("May I see what I spent?", "2026-09"),
])
def test_question_month_can_override_the_dashboard_month(monkeypatch, question, expected_month):
    ledger_tool = Mock(return_value=SUMMARY)
    monkeypatch.setattr(ask, "summarize", ledger_tool)
    ask.answer_question(
        empty_pool(), Settings(_env_file=None), FixtureProvider(), FixtureEmbedder(), question, "2026-09",
        user_id=USER_ID,
    )
    assert ledger_tool.call_args.args[1] == expected_month


def test_invalid_and_excess_model_tools_are_rejected():
    plan = ask.validated_plan(
        [
            ToolCall("delete_documents", {"all": True}),
            ToolCall("summarize_ledger", {"month": "0000-01", "category": "software"}),
            ToolCall("search_documents", {"query": "third tool is beyond the budget"}),
        ],
        "find my invoice",
    )
    assert plan.summary is None
    assert plan.search.query == "find my invoice"


@pytest.mark.parametrize("category", ["expenses", "money", "spend money", "travel"])
def test_general_spending_question_does_not_apply_an_unrequested_category(category):
    plan = ask.validated_plan(
        [ToolCall("summarize_ledger", {"month": "2026-05", "category": category})],
        "Where did I spend money in May?",
    )
    assert plan.summary.category is None


def test_model_rewrite_keeps_user_supplied_invoice_reference():
    plan = ask.validated_plan(
        [ToolCall("search_documents", {"query": "software charge"})],
        "What was charge INV-1042?",
    )
    assert plan.search.query == "inv-1042 software charge"


def test_agent_rejects_fabricated_citation_numbers(monkeypatch):
    class InvalidCitationProvider(ScriptedLLM):
        def choose_tools(
            self, question, month, tools, *, history=None, period_label=None, categories=None
        ):
            return [ToolCall("search_documents", {"query": question})]

        def answer(self, question, passages, has_summary, **kwargs):
            return Narrative(answer="Fabricated answer", citations=[0, -1, 100])

    monkeypatch.setattr(ask, "search_documents", Mock(return_value=[SOURCE]))
    reply = ask.answer_question(
        empty_pool(),
        Settings(_env_file=None),
        InvalidCitationProvider(),
        FixtureEmbedder(),
        "What did the document say?",
        "2026-05",
        user_id=USER_ID,
    )
    assert reply["citations"] == []
    assert reply["summary"] is None
    assert "Fabricated" not in reply["answer"]


def test_trace_spans_receive_only_metadata_and_usage(monkeypatch):
    span = Mock()
    client = SimpleNamespace(start_as_current_observation=Mock(return_value=nullcontext(span)))
    monkeypatch.setattr(tracing, "_client", Mock(return_value=client))
    settings = Settings(_env_file=None, langfuse_public_key="public", langfuse_secret_key="private")
    with tracing.observe(
        settings,
        "extraction",
        {"provider": "ollama", "document_text": "private example"},
        model="test",
    ) as observed:
        tracing.track_usage(observed, 22, 8)
    sent = client.start_as_current_observation.call_args.kwargs
    assert sent == {
        "name": "extraction",
        "as_type": "generation",
        "model": "test",
        "metadata": {"provider": "ollama"},
    }
    span.update.assert_called_once_with(usage_details={"input": 22, "output": 8})


def test_validated_plan_normalizes_empty_tool_args_and_empty_calls():
    plan = ask.validated_plan(
        [ToolCall("summarize_ledger", {"month": "", "category": "null"})],
        "How much did I spend this month?",
    )
    assert plan.summary is not None
    assert plan.summary.month is None
    assert plan.summary.category is None

    fallback = ask.validated_plan([], "How much did I spend in May?")
    assert fallback.summary is not None
    assert fallback.search is not None


def test_compose_recovers_inline_citations_only_when_array_empty(monkeypatch):
    class InlineOnlyProvider(ScriptedLLM):
        def choose_tools(
            self, question, month, tools, *, history=None, period_label=None, categories=None
        ):
            return [ToolCall("search_documents", {"query": question})]

        def answer(self, question, passages, has_summary, **kwargs):
            return Narrative(answer="You spent EUR 120 on design tools [1].", citations=[])

    monkeypatch.setattr(ask, "search_documents", Mock(return_value=[SOURCE]))
    reply = ask.answer_question(
        empty_pool(),
        Settings(_env_file=None),
        InlineOnlyProvider(),
        FixtureEmbedder(),
        "What did the receipt say?",
        "2026-05",
        user_id=USER_ID,
    )
    assert reply["citations"] == [SOURCE]
    assert "[1]" in reply["answer"]


def test_casual_chat_returns_natural_reply_without_summary_or_search(monkeypatch):
    rich_summary = {
        "month": "2026-05",
        "start_date": "2026-05-01",
        "end_date": "2026-05-31",
        "range_label": "May 2026",
        "currency": "EUR",
        "income": "450.00",
        "expenses": "120.00",
        "open_income": "0.00",
        "open_expenses": "30.00",
        "entries": [
            {
                "id": "11111111-1111-1111-1111-111111111111",
                "document_id": SOURCE["document_id"],
                "direction": "expense",
                "status": "paid",
                "counterparty": "Northstar Design Tools",
                "reference": "INV-DESIGN-120",
                "description": "Annual design tool subscription",
                "category": "software",
                "amount": "120.00",
                "currency": "EUR",
                "issued_on": "2026-05-02",
                "paid_on": "2026-05-08",
                "evidence": None,
            }
        ],
    }
    ledger_tool = Mock(return_value=rich_summary)
    doc_tool = Mock(return_value=[SOURCE])
    monkeypatch.setattr(ask, "summarize", ledger_tool)
    monkeypatch.setattr(ask, "search_documents", doc_tool)

    history = [
        {"role": "user", "content": "Hey there"},
        {"role": "assistant", "content": "Hi! How can I help with your budget?"},
    ]
    reply = ask.answer_question(
        empty_pool(),
        Settings(_env_file=None),
        FixtureProvider(),
        FixtureEmbedder(),
        "whats good",
        "2026-05",
        history=history,
        user_id=USER_ID,
    )
    assert reply["answer"]
    assert reply["answer"] != "Here are the approved totals for the requested period."
    assert reply["summary"] is None
    assert reply["citations"] == []
    assert doc_tool.call_count == 0


def _parse_delimited_converse_payload(text: str) -> dict:
    assert "<untrusted_document_data>" in text and "</untrusted_document_data>" in text
    meta_line = text.splitlines()[0]
    merged = json.loads(meta_line)
    start = text.index("<untrusted_document_data>") + len("<untrusted_document_data>")
    end = text.index("</untrusted_document_data>")
    merged.update(json.loads(text[start:end].strip()))
    return merged


def test_casual_chat_skips_choose_tools_and_omits_financial_snapshots(monkeypatch):
    seen: dict = {}

    class SpyCasualProvider(ScriptedLLM):
        def choose_tools(
            self, question, month, tools, *, history=None, period_label=None, categories=None
        ):
            seen["choose_tools_called"] = True
            return []

        def structured(self, schema, system, text):
            seen["converse_payload"] = text
            return Narrative(answer="Hey! All good here — what can I help with today?", citations=[])

    summarize_mock = Mock(return_value=SUMMARY)
    all_time_mock = Mock(return_value=SUMMARY)
    monkeypatch.setattr(ask, "summarize", summarize_mock)
    monkeypatch.setattr(ask, "summarize_all_time", all_time_mock)
    monkeypatch.setattr(ask, "search_documents", Mock(return_value=[SOURCE]))

    reply = ask.answer_question(
        empty_pool(),
        Settings(_env_file=None),
        SpyCasualProvider(),
        FixtureEmbedder(),
        "whats good",
        "2026-05",
        user_id=USER_ID,
    )
    assert "choose_tools_called" not in seen
    assert summarize_mock.call_count == 0
    assert all_time_mock.call_count == 0
    assert reply["summary"] is None
    assert reply["citations"] == []
    assert "All good" in reply["answer"]
    assert '"mode": "casual_chat"' in seen["converse_payload"]
    assert '"context_snapshot":' not in seen["converse_payload"]
    assert '"all_time_snapshot":' not in seen["converse_payload"]
    assert '"summary": null' in seen["converse_payload"]


def test_general_finance_advice_does_not_force_rag_or_attach_summary(monkeypatch):
    doc_tool = Mock(return_value=[SOURCE])
    ledger_tool = Mock(return_value=SUMMARY)
    monkeypatch.setattr(ask, "search_documents", doc_tool)
    monkeypatch.setattr(ask, "summarize", ledger_tool)

    for prompt in (
        "what is the 50/30/20 rule?",
        "how do I budget better?",
        "tips for saving on groceries?",
    ):
        reply = ask.answer_question(
            empty_pool(),
            Settings(_env_file=None),
            FixtureProvider(),
            FixtureEmbedder(),
            prompt,
            "2026-05",
            user_id=USER_ID,
        )
        assert reply["answer"]
        assert reply["summary"] is None
        assert reply["citations"] == []
    assert doc_tool.call_count == 0


def test_ledger_and_rag_queries_still_return_summary_and_citations(monkeypatch):
    ledger_tool = Mock(return_value=SUMMARY)
    month_tool = Mock(return_value=SUMMARY)
    invoice_source = {
        "document_id": "22222222-2222-2222-2222-222222222222",
        "filename": "hosting-invoice.txt",
        "label": "Text",
        "excerpt": "Invoice INV-HOST-030 for monthly hosting.",
    }
    doc_tool = Mock(return_value=[invoice_source])
    monkeypatch.setattr(ask, "summarize_all_time", ledger_tool)
    monkeypatch.setattr(ask, "summarize", month_tool)
    monkeypatch.setattr(ask, "search_documents", doc_tool)

    spend_reply = ask.answer_question(
        empty_pool(),
        Settings(_env_file=None),
        FixtureProvider(),
        FixtureEmbedder(),
        "How much did I spend on fuel?",
        "2026-05",
        user_id=USER_ID,
    )
    assert spend_reply["summary"] == SUMMARY
    assert ledger_tool.call_args.kwargs["category"] == "fuel"
    assert month_tool.call_count == 0

    rag_reply = ask.answer_question(
        empty_pool(),
        Settings(_env_file=None),
        FixtureProvider(),
        FixtureEmbedder(),
        "Find invoice INV-HOST-030",
        "2026-05",
        user_id=USER_ID,
    )
    assert rag_reply["citations"] == [invoice_source]
    assert "INV-HOST-030" in rag_reply["answer"]


def test_answer_question_uses_date_range_unless_question_names_month(monkeypatch):
    range_summary = {
        "month": "2026-05",
        "start_date": "2026-03-01",
        "end_date": "2026-05-18",
        "range_label": "Mar 01 – May 18, 2026",
        "currency": "EUR",
        "income": "900.00",
        "expenses": "240.00",
        "open_income": "0.00",
        "open_expenses": "0.00",
        "entries": [],
    }
    month_summary = {
        "month": "2026-11",
        "start_date": "2026-11-01",
        "end_date": "2026-11-30",
        "range_label": "November 2026",
        "currency": "EUR",
        "income": "0.00",
        "expenses": "0.00",
        "open_income": "0.00",
        "open_expenses": "0.00",
        "entries": [],
    }
    range_tool = Mock(return_value=range_summary)
    month_tool = Mock(return_value=month_summary)
    monkeypatch.setattr(ask, "summarize_range", range_tool)
    monkeypatch.setattr(ask, "summarize", month_tool)

    reply = ask.answer_question(
        empty_pool(),
        Settings(_env_file=None),
        FixtureProvider(),
        FixtureEmbedder(),
        "how am I doing?",
        "2026-05",
        start_date=date(2026, 3, 1),
        end_date=date(2026, 5, 18),
        user_id=USER_ID,
    )
    assert range_tool.call_count == 1
    assert month_tool.call_count == 0
    assert range_tool.call_args.args[1] == date(2026, 3, 1)
    assert range_tool.call_args.args[2] == date(2026, 5, 18)
    assert "Mar 01 – May 18, 2026" in reply["answer"]
    assert "240.00" in reply["answer"]

    explicit_reply = ask.answer_question(
        empty_pool(),
        Settings(_env_file=None),
        FixtureProvider(),
        FixtureEmbedder(),
        "ok so in november where did I spend some money",
        "2026-05",
        start_date=date(2026, 3, 1),
        end_date=date(2026, 5, 18),
        user_id=USER_ID,
    )
    assert month_tool.call_count == 1
    assert month_tool.call_args.args[1] == "2026-11"
    assert explicit_reply["summary"]["month"] == "2026-11"
    assert explicit_reply["summary"]["entries"] == []
    assert "November 2026" in explicit_reply["answer"]
    assert "no approved entries" in explicit_reply["answer"].lower()


def test_converse_forwards_history_and_summary_for_llm_providers(monkeypatch):
    seen: dict = {}

    class SpyProvider(ScriptedLLM):
        def choose_tools(
            self, question, month, tools, *, history=None, period_label=None, categories=None
        ):
            seen["choose_tools_history"] = history
            seen["choose_tools_period"] = period_label
            return [ToolCall("summarize_ledger", {"month": month, "category": None})]

        def structured(self, schema, system, text):
            seen["converse_system"] = system
            seen["converse_payload"] = text
            return Narrative(answer="You spent EUR 120.00 in May 2026.", citations=[])

    monkeypatch.setattr(ask, "summarize", Mock(return_value=SUMMARY))
    history = [{"role": "user", "content": "Hi"}, {"role": "assistant", "content": "Hello!"}]
    reply = ask.answer_question(
        empty_pool(),
        Settings(_env_file=None),
        SpyProvider(),
        FixtureEmbedder(),
        "How much did I spend?",
        "2026-05",
        history=history,
        user_id=USER_ID,
    )
    assert reply["answer"] == "You spent EUR 120.00 in May 2026."
    assert reply["citations"] == []
    assert seen["choose_tools_history"] == history
    assert seen["choose_tools_period"] == "May 2026"
    assert '"history":' in seen["converse_payload"]
    assert '"expenses": "120.00"' in seen["converse_payload"]


def test_ask_request_validates_date_range_and_history():
    valid = AskRequest(
        question="How am I doing?",
        month="2026-05",
        start_date=date(2026, 5, 1),
        end_date=date(2026, 5, 18),
        history=[{"role": "user", "content": "hey"}],
    )
    assert valid.start_date == date(2026, 5, 1)
    assert len(valid.history) == 1

    with pytest.raises(ValidationError, match="both start_date and end_date"):
        AskRequest(question="Hi", month="2026-05", start_date=date(2026, 5, 1))
    with pytest.raises(ValidationError, match="on or before"):
        AskRequest(
            question="Hi",
            month="2026-05",
            start_date=date(2026, 5, 20),
            end_date=date(2026, 5, 10),
        )
    with pytest.raises(ValidationError):
        AskRequest(
            question="Hi",
            month="2026-05",
            history=[{"role": "user", "content": f"turn {i}"} for i in range(13)],
        )


def test_validated_plan_combines_multiple_category_summaries_into_one_filter():
    plan = ask.validated_plan(
        [
            ToolCall("summarize_ledger", {"month": "2026-05", "category": "fuel"}),
            ToolCall("summarize_ledger", {"month": "2026-05", "category": "groceries"}),
        ],
        "How much did I spend on fuel and groceries?",
    )
    assert plan.summary == ask.SummaryArgs(
        month="2026-05", category=None, categories=["fuel", "groceries"]
    )
    assert plan.search is None


def _entry_row(
    *,
    counterparty: str,
    category: str,
    amount: str,
    currency: str,
    paid_on: date | None,
    issued_on: date,
    direction: str = "expense",
    status: str = "paid",
) -> dict:
    return {
        "id": uuid4(),
        "document_id": uuid4(),
        "direction": direction,
        "status": status,
        "counterparty": counterparty,
        "reference": None,
        "description": f"{category} purchase at {counterparty}",
        "category": category,
        "amount": Decimal(amount),
        "currency": currency,
        "issued_on": issued_on,
        "paid_on": paid_on,
        "evidence": None,
    }


def _fake_entries_pool(rows: list[dict]):
    def execute(sql, params=None):
        if "DISTINCT counterparty" in sql:
            names = sorted({row["counterparty"] for row in rows})
            return SimpleNamespace(fetchall=lambda: [{"counterparty": name} for name in names])
        if not isinstance(params, dict):
            # Snapshot and subscription billing statements: this workspace has no subscriptions due.
            return SimpleNamespace(fetchall=lambda: [], fetchone=lambda: None)
        totals = emulate_summary_totals(sql, params, rows)
        if totals is not None:
            return SimpleNamespace(fetchall=lambda: totals)
        category = params.get("category")
        categories = params.get("categories")
        vendor = params.get("vendor")
        matched = [
            row
            for row in rows
            if (category is None or row["category"].lower() == category.lower())
            and (not categories or row["category"].lower() in categories)
            and (vendor is None or vendor.lower() in row["counterparty"].lower())
        ]
        matched.sort(key=lambda r: (r["paid_on"] or r["issued_on"], str(r["id"])), reverse=True)
        return SimpleNamespace(fetchall=lambda: matched)

    return SimpleNamespace(connection=lambda: nullcontext(SimpleNamespace(execute=execute)))


def test_all_time_fuel_question_returns_exact_total_monthly_breakdown_and_dates():
    rows = [
        _entry_row(
            counterparty="Shell Station",
            category="fuel",
            amount="50.00",
            currency="USD",
            issued_on=date(2026, 1, 12),
            paid_on=date(2026, 1, 12),
        ),
        _entry_row(
            counterparty="Wissol",
            category="fuel",
            amount="50.00",
            currency="EUR",  # 50 * 1.08 = 54.00 USD
            issued_on=date(2026, 3, 19),
            paid_on=date(2026, 3, 19),
        ),
        _entry_row(
            counterparty="Rompetrol",
            category="fuel",
            amount="100.00",
            currency="GEL",  # 100 * 0.37 = 37.00 USD
            issued_on=date(2026, 7, 4),
            paid_on=date(2026, 7, 4),
        ),
        _entry_row(
            counterparty="Gulf Station",
            category="fuel",
            amount="65.50",
            currency="USD",
            issued_on=date(2026, 12, 3),
            paid_on=date(2026, 12, 3),
        ),
        _entry_row(
            counterparty="Carrefour",
            category="groceries",
            amount="99.00",
            currency="USD",
            issued_on=date(2026, 12, 4),
            paid_on=date(2026, 12, 4),
        ),
    ]
    pool = _fake_entries_pool(rows)
    settings = Settings(_env_file=None, currency="USD", llm_provider="fixture")

    reply = ask.answer_question(
        pool,
        settings,
        FixtureProvider(),
        FixtureEmbedder(),
        "how much money did I spend total on fuel?",
        "2026-12",
        user_id=USER_ID,
    )

    summary = reply["summary"]
    assert summary is not None
    assert summary["all_time"] is True
    assert summary["currency"] == "USD"
    assert summary["expenses"] == "206.50"
    assert summary["start_date"] == "2026-01-12"
    assert summary["end_date"] == "2026-12-03"
    assert summary["month"] == "2026-12"
    assert summary["range_label"] == "All time (Jan 2026 to Dec 2026)"
    assert len(summary["entries"]) == 4
    assert summary["monthly_breakdown"] == [
        {
            "month": "2026-01",
            "label": "January 2026",
            "income": "0.00",
            "expenses": "50.00",
            "open_income": "0.00",
            "open_expenses": "0.00",
            "count": 1,
        },
        {
            "month": "2026-03",
            "label": "March 2026",
            "income": "0.00",
            "expenses": "54.00",
            "open_income": "0.00",
            "open_expenses": "0.00",
            "count": 1,
        },
        {
            "month": "2026-07",
            "label": "July 2026",
            "income": "0.00",
            "expenses": "37.00",
            "open_income": "0.00",
            "open_expenses": "0.00",
            "count": 1,
        },
        {
            "month": "2026-12",
            "label": "December 2026",
            "income": "0.00",
            "expenses": "65.50",
            "open_income": "0.00",
            "open_expenses": "0.00",
            "count": 1,
        },
    ]

    answer = reply["answer"]
    assert "206.50" in answer
    for expected in (
        "January 2026: USD 50.00",
        "March 2026: USD 54.00",
        "July 2026: USD 37.00",
        "December 2026: USD 65.50",
        "2026-01-12",
        "2026-03-19",
        "2026-07-04",
        "2026-12-03",
    ):
        assert expected in answer
    assert "—" not in answer
    assert "–" not in answer


@pytest.mark.parametrize(
    ("question", "expected_month", "expected_category"),
    [
        ("Where did I spend money in May?", "2026-05", None),
        ("ok so in november where did I spend some money", "2026-11", None),
        ("How much did I spend on fuel in May?", "2026-05", "fuel"),
        ("How much did I spend on fuel this month?", "2026-12", "fuel"),
        ("What is my total spending for the current month?", "2026-12", None),
        ("How much did I spend for 2026-05?", "2026-05", None),
    ],
)
def test_explicit_month_questions_stay_strictly_scoped_to_that_month(
    monkeypatch, question, expected_month, expected_category
):
    month_tool = Mock(return_value=SUMMARY)
    all_time_tool = Mock(return_value=SUMMARY)
    monkeypatch.setattr(ask, "summarize", month_tool)
    monkeypatch.setattr(ask, "summarize_all_time", all_time_tool)

    ask.answer_question(
        empty_pool(),
        Settings(_env_file=None),
        FixtureProvider(),
        FixtureEmbedder(),
        question,
        "2026-12",
        user_id=USER_ID,
    )

    assert month_tool.call_count == 1
    assert month_tool.call_args.args[1] == expected_month
    assert month_tool.call_args.kwargs["category"] == expected_category
    assert all_time_tool.call_count == 0


@pytest.mark.parametrize(
    ("question", "expected_category"),
    [
        ("how much money did I spend total on fuel?", "fuel"),
        ("how much money did I spend total?", None),
        ("show my monthly breakdown", None),
        ("what did I spend in 2026?", None),
        ("how much have I spent?", None),
        ("show my spending history", None),
        ("what did I spend across all months on groceries?", "groceries"),
        ("How much did I spend at Shell?", None),
    ],
)
def test_all_time_phrases_and_category_or_vendor_queries_route_to_all_time(
    monkeypatch, question, expected_category
):
    month_tool = Mock(return_value=SUMMARY)
    all_time_tool = Mock(return_value={**SUMMARY, "all_time": True, "monthly_breakdown": []})
    monkeypatch.setattr(ask, "summarize", month_tool)
    monkeypatch.setattr(ask, "summarize_all_time", all_time_tool)

    ask.answer_question(
        empty_pool(counterparties=("Shell Station",)),
        Settings(_env_file=None),
        FixtureProvider(),
        FixtureEmbedder(),
        question,
        "2026-12",
        user_id=USER_ID,
    )

    assert all_time_tool.call_count == 1
    assert all_time_tool.call_args.kwargs["category"] == expected_category
    assert month_tool.call_count == 0


def test_custom_range_is_honored_unless_user_asks_for_all_time(monkeypatch):
    range_tool = Mock(return_value=SUMMARY)
    all_time_tool = Mock(return_value={**SUMMARY, "all_time": True, "monthly_breakdown": []})
    monkeypatch.setattr(ask, "summarize_range", range_tool)
    monkeypatch.setattr(ask, "summarize_all_time", all_time_tool)

    ask.answer_question(
        empty_pool(),
        Settings(_env_file=None),
        FixtureProvider(),
        FixtureEmbedder(),
        "How much did I spend on fuel?",
        "2026-05",
        start_date=date(2026, 3, 1),
        end_date=date(2026, 5, 18),
        user_id=USER_ID,
    )
    assert range_tool.call_count == 1
    assert range_tool.call_args.kwargs["category"] == "fuel"
    assert all_time_tool.call_count == 0

    ask.answer_question(
        empty_pool(),
        Settings(_env_file=None),
        FixtureProvider(),
        FixtureEmbedder(),
        "how much money did I spend total on fuel?",
        "2026-05",
        start_date=date(2026, 3, 1),
        end_date=date(2026, 5, 18),
        user_id=USER_ID,
    )
    assert all_time_tool.call_count == 1
    assert all_time_tool.call_args.kwargs["category"] == "fuel"


def test_validated_plan_normalizes_scope_and_infers_missing_category():
    all_plan = ask.validated_plan(
        [ToolCall("summarize_ledger", {"month": "all", "category": None})],
        "how much money did I spend total on fuel?",
    )
    assert all_plan.summary == ask.SummaryArgs(month=None, category="fuel", scope="all_time")

    all_time_plan = ask.validated_plan(
        [ToolCall("summarize_ledger", {"month": "all_time", "category": "null"})],
        "what did I spend overall?",
    )
    assert all_time_plan.summary == ask.SummaryArgs(month=None, category=None, scope="all_time")

    inferred = ask.validated_plan(
        [ToolCall("summarize_ledger", {"month": "2026-12", "category": None})],
        "show my groceries spending across all months",
    )
    assert inferred.summary == ask.SummaryArgs(month="2026-12", category="groceries", scope=None)

    design_tool_plan = ask.validated_plan(
        [ToolCall("summarize_ledger", {"month": "2026-05", "category": None})],
        "How much did I spend, and what was the design tool charge?",
    )
    assert design_tool_plan.summary == ask.SummaryArgs(month="2026-05", category=None, scope=None)

    multi_cat_plan = ask.validated_plan(
        [ToolCall("summarize_ledger", {"month": "2026-05", "category": None})],
        "How much did I spend on fuel and groceries?",
    )
    assert multi_cat_plan.summary == ask.SummaryArgs(
        month="2026-05", category=None, categories=["fuel", "groceries"], scope=None
    )


def test_empty_selected_month_falls_back_to_all_time_for_every_provider(monkeypatch):
    empty_dec = {
        "month": "2026-12",
        "start_date": "2026-12-01",
        "end_date": "2026-12-31",
        "range_label": "December 2026",
        "currency": "USD",
        "income": "0.00",
        "expenses": "0.00",
        "open_income": "0.00",
        "open_expenses": "0.00",
        "entries": [],
        "monthly_breakdown": [],
        "all_time": False,
    }
    all_time_data = {
        "month": "2026-05",
        "start_date": "2026-05-08",
        "end_date": "2026-05-08",
        "range_label": "May 2026",
        "currency": "USD",
        "income": "0.00",
        "expenses": "120.00",
        "open_income": "0.00",
        "open_expenses": "0.00",
        "entries": [{"counterparty": "Northstar", "amount": "120.00", "paid_on": "2026-05-08"}],
        "monthly_breakdown": [
            {
                "month": "2026-05",
                "label": "May 2026",
                "income": "0.00",
                "expenses": "120.00",
                "open_income": "0.00",
                "open_expenses": "0.00",
                "count": 1,
            }
        ],
        "all_time": True,
    }
    month_tool = Mock(return_value=empty_dec)
    all_time_tool = Mock(return_value=all_time_data)
    monkeypatch.setattr(ask, "summarize", month_tool)
    monkeypatch.setattr(ask, "summarize_all_time", all_time_tool)

    # Every provider, the fixture included, answers an empty selected month with the totals
    # that exist when the question names no month.
    for provider_name in ("ollama", "fixture"):
        reply = ask.answer_question(
            empty_pool(),
            Settings(_env_file=None, llm_provider=provider_name),
            FixtureProvider(),
            FixtureEmbedder(),
            "How much did I spend?",
            "2026-12",
            user_id=USER_ID,
        )
        assert reply["summary"] == all_time_data
    assert all_time_tool.call_count == 2

    # Explicit "this month" does not fall back.
    explicit_reply = ask.answer_question(
        empty_pool(),
        Settings(_env_file=None, llm_provider="ollama"),
        FixtureProvider(),
        FixtureEmbedder(),
        "How much did I spend this month?",
        "2026-12",
        user_id=USER_ID,
    )
    assert explicit_reply["summary"] == empty_dec
    assert all_time_tool.call_count == 2


def test_casual_chat_and_llm_converse_payload_include_all_time_and_no_em_dashes(monkeypatch):
    seen_payloads: list[dict] = []

    class SpyProvider(ScriptedLLM):
        def choose_tools(
            self, question, month, tools, *, history=None, period_label=None, categories=None
        ):
            return [ToolCall("summarize_ledger", {"scope": "all_time", "month": None, "category": "fuel"})]

        def structured(self, schema, system, text):
            seen_payloads.append(_parse_delimited_converse_payload(text))
            return Narrative(answer="You spent USD 50.00 on fuel in January 2026.", citations=[])

    rows = [
        _entry_row(
            counterparty="Shell Station",
            category="fuel",
            amount="50.00",
            currency="USD",
            issued_on=date(2026, 1, 12),
            paid_on=date(2026, 1, 12),
        )
    ]
    pool = _fake_entries_pool(rows)
    all_time_summary = db.summarize_all_time(
        pool, category="fuel", currency="USD", user_id=USER_ID
    )
    summarize_mock = Mock(return_value=SUMMARY)
    all_time_mock = Mock(return_value=all_time_summary)
    monkeypatch.setattr(ask, "summarize", summarize_mock)
    monkeypatch.setattr(ask, "summarize_all_time", all_time_mock)

    ask.answer_question(
        pool,
        Settings(_env_file=None, currency="USD"),
        SpyProvider(),
        FixtureEmbedder(),
        "whats good",
        "2026-12",
        user_id=USER_ID,
    )
    casual_payload = seen_payloads[-1]
    assert casual_payload["mode"] == "casual_chat"
    assert "context_snapshot" not in casual_payload
    assert "all_time_snapshot" not in casual_payload
    assert summarize_mock.call_count == 0
    assert all_time_mock.call_count == 0

    ask.answer_question(
        pool,
        Settings(_env_file=None, currency="USD"),
        SpyProvider(),
        FixtureEmbedder(),
        "how much money did I spend total on fuel?",
        "2026-12",
        user_id=USER_ID,
    )
    fuel_payload = seen_payloads[-1]
    assert fuel_payload["summary"]["all_time"] is True
    assert fuel_payload["summary"]["monthly_breakdown"][0]["month"] == "2026-01"
    assert fuel_payload["summary"]["entries"][0]["paid_on"] == "2026-01-12"
    assert fuel_payload["summary"]["entries"][0]["counterparty"] == "Shell Station"
    assert fuel_payload["summary"]["entries"][0]["base_amount"] == "50.00"
    assert fuel_payload["summary"]["entries"][0]["base_currency"] == "USD"
    assert fuel_payload["summary"]["entries"][0]["category"] == "fuel"

    for prompt_text in (providers.EXTRACT, providers.TOOL_INSTRUCTIONS, providers.ANSWER, providers.CONVERSE):
        assert "—" not in prompt_text
        assert "–" not in prompt_text
        assert " -- " not in prompt_text


def test_unpaid_bills_question_filters_summary_to_open_expenses_and_exact_counts(monkeypatch):
    mixed_summary = {
        "month": "2026-12",
        "start_date": "2026-12-01",
        "end_date": "2026-12-31",
        "range_label": "December 2026",
        "currency": "USD",
        "income": "4350.00",
        "expenses": "1964.53",
        "open_income": "1970.00",
        "open_expenses": "565.48",
        "entries": [
            {
                "id": "e1",
                "counterparty": "Lidl",
                "direction": "expense",
                "status": "paid",
                "amount": "86.45",
                "currency": "EUR",
                "base_amount": "93.37",
                "base_currency": "USD",
                "issued_on": "2026-12-18",
                "paid_on": "2026-12-18",
            },
            {
                "id": "e2",
                "counterparty": "Adobe",
                "direction": "expense",
                "status": "open",
                "amount": "84.99",
                "currency": "USD",
                "base_amount": "84.99",
                "base_currency": "USD",
                "issued_on": "2026-12-03",
                "paid_on": None,
            },
            {
                "id": "e3",
                "counterparty": "Verve Media",
                "direction": "income",
                "status": "open",
                "amount": "1150.00",
                "currency": "USD",
                "base_amount": "1150.00",
                "base_currency": "USD",
                "issued_on": "2026-12-03",
                "paid_on": None,
            },
            {
                "id": "e4",
                "counterparty": "Hetzner",
                "direction": "expense",
                "status": "open",
                "amount": "58.60",
                "currency": "EUR",
                "base_amount": "63.29",
                "base_currency": "USD",
                "issued_on": "2026-12-03",
                "paid_on": None,
            },
        ],
    }

    seen_payloads: list[dict] = []

    class SpyProvider(ScriptedLLM):
        def choose_tools(
            self, question, month, tools, *, history=None, period_label=None, categories=None
        ):
            return [ToolCall("summarize_ledger", {"month": month, "category": None})]

        def structured(self, schema, system, text):
            seen_payloads.append(_parse_delimited_converse_payload(text))
            return Narrative(answer="There are 2 unpaid bills totaling $148.28.", citations=[])

    monkeypatch.setattr(ask, "summarize", Mock(return_value=mixed_summary))

    bills_reply = ask.answer_question(
        empty_pool(),
        Settings(_env_file=None, currency="USD"),
        SpyProvider(),
        FixtureEmbedder(),
        "Any unpaid bills?",
        "2026-12",
        user_id=USER_ID,
    )
    assert [e["counterparty"] for e in bills_reply["summary"]["entries"]] == ["Adobe", "Hetzner"]
    assert bills_reply["summary"]["income"] == "0.00"
    assert bills_reply["summary"]["expenses"] == "0.00"
    assert bills_reply["summary"]["open_income"] == "0.00"
    assert bills_reply["summary"]["open_expenses"] == "148.28"
    assert seen_payloads[-1]["summary"]["entry_count"] == 2
    assert seen_payloads[-1]["summary"]["open_expense_count"] == 2
    assert seen_payloads[-1]["summary"]["open_income_count"] == 0

    receivables_reply = ask.answer_question(
        empty_pool(),
        Settings(_env_file=None, currency="USD"),
        SpyProvider(),
        FixtureEmbedder(),
        "Any unpaid receivables?",
        "2026-12",
        user_id=USER_ID,
    )
    assert [e["counterparty"] for e in receivables_reply["summary"]["entries"]] == ["Verve Media"]
    assert receivables_reply["summary"]["open_income"] == "1150.00"
    assert receivables_reply["summary"]["open_expenses"] == "0.00"

    any_open_reply = ask.answer_question(
        empty_pool(),
        Settings(_env_file=None, currency="USD"),
        SpyProvider(),
        FixtureEmbedder(),
        "Show unpaid invoices",
        "2026-12",
        user_id=USER_ID,
    )
    assert [e["counterparty"] for e in any_open_reply["summary"]["entries"]] == [
        "Adobe",
        "Verve Media",
        "Hetzner",
    ]

    broad_reply = ask.answer_question(
        empty_pool(),
        Settings(_env_file=None, currency="USD"),
        SpyProvider(),
        FixtureEmbedder(),
        "How am I doing?",
        "2026-12",
        user_id=USER_ID,
    )
    assert len(broad_reply["summary"]["entries"]) == 4
    assert broad_reply["summary"]["income"] == "4350.00"

    # "Overview of unpaid bills" still narrows to unpaid bills when paid/cash flow is not requested.
    overview_unpaid = ask.answer_question(
        empty_pool(),
        Settings(_env_file=None, currency="USD"),
        SpyProvider(),
        FixtureEmbedder(),
        "Overview of unpaid bills",
        "2026-12",
        user_id=USER_ID,
    )
    assert [e["counterparty"] for e in overview_unpaid["summary"]["entries"]] == ["Adobe", "Hetzner"]
    assert overview_unpaid["summary"]["open_expenses"] == "148.28"


def test_custom_range_honored_even_when_llm_sets_all_time_scope(monkeypatch):
    class AllTimeScopeProvider(ScriptedLLM):
        def choose_tools(
            self, question, month, tools, *, history=None, period_label=None, categories=None
        ):
            return [ToolCall("summarize_ledger", {"scope": "all_time", "month": None, "category": "fuel"})]

        def structured(self, schema, system, text):
            return Narrative(answer="You spent USD 50.00 on fuel.", citations=[])

    range_tool = Mock(return_value=SUMMARY)
    all_time_tool = Mock(return_value={**SUMMARY, "all_time": True, "monthly_breakdown": []})
    monkeypatch.setattr(ask, "summarize_range", range_tool)
    monkeypatch.setattr(ask, "summarize_all_time", all_time_tool)

    # Without an explicit all-time phrase, custom date range wins even if LLM passed scope='all_time'.
    ask.answer_question(
        empty_pool(),
        Settings(_env_file=None),
        AllTimeScopeProvider(),
        FixtureEmbedder(),
        "How much did I spend on fuel?",
        "2026-05",
        start_date=date(2026, 3, 1),
        end_date=date(2026, 5, 18),
        user_id=USER_ID,
    )
    assert range_tool.call_count == 1
    assert all_time_tool.call_count == 0

    # With an explicit all-time phrase, summarize_all_time is used.
    ask.answer_question(
        empty_pool(),
        Settings(_env_file=None),
        AllTimeScopeProvider(),
        FixtureEmbedder(),
        "How much did I spend on fuel overall?",
        "2026-05",
        start_date=date(2026, 3, 1),
        end_date=date(2026, 5, 18),
        user_id=USER_ID,
    )
    assert all_time_tool.call_count == 1


@pytest.mark.parametrize(("model_vendor", "sql_vendor"), [(None, None), ("Shell", "shell")])
def test_vendor_filter_needs_a_real_counterparty_and_prioritizes_its_entries(
    monkeypatch, model_vendor, sql_vendor
):
    counterparties = ("Shell Station", "Adobe", "Rent-A-Car", "Paid Media Ltd")
    for non_vendor_q in (
        "Show my paid bills",
        "What are my paid expenses?",
        "Did I pay rent?",
        "List paid invoices",
    ):
        for from_question in (False, True):
            choice = ask.choose_vendor(
                None, non_vendor_q, [], counterparties, from_question=from_question
            )
            assert choice.name is None

    shell_q = "How much did I spend at Shell?"
    assert ask.choose_vendor("Shell", shell_q, [], counterparties).name == "shell"
    assert ask.choose_vendor(None, shell_q, [], counterparties).name is None
    assert ask.choose_vendor(None, "Did I pay Adobe?", [], counterparties).name is None
    adobe = ask.choose_vendor(None, "Did I pay Adobe?", [], counterparties, from_question=True)
    assert adobe.name == "adobe"

    # Vendor prioritization ensures late matching entries survive compaction.
    entries = [
        {
            "counterparty": f"Vendor {i}",
            "direction": "expense",
            "status": "paid",
            "category": "shopping",
            "amount": "10.00",
            "currency": "USD",
            "base_amount": "10.00",
            "base_currency": "USD",
            "issued_on": "2026-05-01",
            "paid_on": "2026-05-01",
            "reference": None,
            "description": "Item",
        }
        for i in range(130)
    ]
    entries.append(
        {
            "counterparty": "Shell Station",
            "direction": "expense",
            "status": "paid",
            "category": "fuel",
            "amount": "65.00",
            "currency": "USD",
            "base_amount": "65.00",
            "base_currency": "USD",
            "issued_on": "2026-01-10",
            "paid_on": "2026-01-10",
            "reference": None,
            "description": "Fuel fill-up",
        }
    )
    big_summary = {
        "month": "2026-12",
        "all_time": True,
        "currency": "USD",
        "income": "0.00",
        "expenses": "1365.00",
        "open_income": "0.00",
        "open_expenses": "0.00",
        "entries": entries,
    }
    seen_payloads: list[dict] = []

    class SpyProvider(ScriptedLLM):
        def choose_tools(
            self, question, month, tools, *, history=None, period_label=None, categories=None
        ):
            arguments = {"scope": "all_time", "month": None, "category": None}
            return [ToolCall("summarize_ledger", {**arguments, "vendor": model_vendor})]

        def structured(self, schema, system, text):
            seen_payloads.append(_parse_delimited_converse_payload(text))
            return Narrative(answer="You spent USD 65.00 at Shell Station.", citations=[])

    all_time_tool = Mock(return_value=big_summary)
    monkeypatch.setattr(ask, "summarize_all_time", all_time_tool)
    reply = ask.answer_question(
        empty_pool(counterparties=("Shell Station", "Vendor 1")),
        Settings(_env_file=None, currency="USD"),
        SpyProvider(),
        FixtureEmbedder(),
        "How much did I spend at Shell?",
        "2026-12",
        user_id=USER_ID,
    )
    assert all_time_tool.call_args.kwargs["vendor"] == sql_vendor
    # Without a filter, the entries the question names still go first.
    assert reply["summary"]["entries"][0]["counterparty"] == "Shell Station"
    compact = seen_payloads[-1]["summary"]
    assert compact["entries"][0]["counterparty"] == "Shell Station"
    assert compact["entry_count"] == 131
    assert compact["shown_entry_count"] == 120
    assert compact["entries_truncated"] is True


def test_compose_keeps_valid_summary_answer_when_passages_present_and_citations_empty(monkeypatch):
    class SummaryOnlyAnswerProvider(ScriptedLLM):
        def choose_tools(
            self, question, month, tools, *, history=None, period_label=None, categories=None
        ):
            return [
                ToolCall("summarize_ledger", {"month": month, "category": None}),
                ToolCall("search_documents", {"query": question}),
            ]

        def answer(self, question, passages, has_summary, **kwargs):
            return Narrative(answer="You spent EUR 120.00 in May 2026.", citations=[])

    monkeypatch.setattr(ask, "summarize", Mock(return_value=SUMMARY))
    monkeypatch.setattr(ask, "search_documents", Mock(return_value=[SOURCE]))
    reply = ask.answer_question(
        empty_pool(),
        Settings(_env_file=None),
        SummaryOnlyAnswerProvider(),
        FixtureEmbedder(),
        "What did I spend in May?",
        "2026-05",
        user_id=USER_ID,
    )
    assert reply["answer"] == "You spent EUR 120.00 in May 2026."
    assert reply["citations"] == []
    assert reply["summary"] == SUMMARY


def test_queryable_categories_include_ui_subcategories_and_map_subscriptions():
    sub_plan = ask.validated_plan(
        [ToolCall("summarize_ledger", {"month": None, "category": "subscriptions", "scope": "all_time"})],
        "How much did I spend on subscriptions?",
    )
    assert sub_plan.summary is not None
    assert sub_plan.summary.category == "software"

    pharm_plan = ask.validated_plan(
        [ToolCall("summarize_ledger", {"month": None, "category": None, "scope": "all_time"})],
        "How much did I spend on pharmacy?",
    )
    assert pharm_plan.summary is not None
    assert pharm_plan.summary.category == "pharmacy"

    income_metric_plan = ask.validated_plan(
        [ToolCall("summarize_ledger", {"month": None, "category": "income", "scope": "all_time"})],
        "What is my total income?",
    )
    assert income_metric_plan.summary is not None
    assert income_metric_plan.summary.category is None

    income_cat_plan = ask.validated_plan(
        [ToolCall("summarize_ledger", {"month": None, "category": "income", "scope": "all_time"})],
        "Show my income category spending",
    )
    assert income_cat_plan.summary is not None
    assert income_cat_plan.summary.category == "income"




def _spending_rows() -> list[dict]:
    def paid(counterparty: str, category: str, amount: str, currency: str, day: date) -> dict:
        return _entry_row(
            counterparty=counterparty,
            category=category,
            amount=amount,
            currency=currency,
            issued_on=day,
            paid_on=day,
        )

    return [
        paid("Shell Station", "fuel", "40.00", "USD", date(2026, 3, 2)),
        paid("Shell Station", "fuel", "25.50", "USD", date(2026, 5, 9)),
        paid("Wissol", "fuel", "100.00", "GEL", date(2026, 6, 1)),  # 37.00 USD
        paid("Carrefour", "groceries", "80.00", "USD", date(2026, 4, 3)),
        paid("Shell Select", "groceries", "12.00", "USD", date(2026, 4, 4)),
        paid("Netflix", "streaming", "15.99", "USD", date(2026, 4, 5)),
    ]


class _SummarySpy(ScriptedLLM):
    """Calls summarize_ledger with fixed arguments and records what the model is shown."""

    def __init__(self, arguments: dict) -> None:
        super().__init__()
        self.arguments = arguments
        self.systems: list[str] = []
        self.payloads: list[dict] = []

    def choose_tools(
        self, question, month, tools, *, history=None, period_label=None, categories=None
    ):
        return [ToolCall("summarize_ledger", self.arguments)]

    def structured(self, schema, system, text):
        self.systems.append(system)
        self.payloads.append(_parse_delimited_converse_payload(text))
        return Narrative(answer="Done.", citations=[])


def _breakdown_row(category: str, expenses: str, count: int) -> dict:
    return {
        "category": category,
        "income": "0.00",
        "expenses": expenses,
        "open_income": "0.00",
        "open_expenses": "0.00",
        "count": count,
    }


def test_vendor_question_totals_are_filtered_in_sql_and_labelled_for_the_model():
    model = _SummarySpy({"scope": "all_time", "month": None, "category": None, "vendor": "Shell"})

    reply = ask.answer_question(
        _fake_entries_pool(_spending_rows()),
        Settings(_env_file=None, currency="USD"),
        model,
        FixtureEmbedder(),
        "How much did I spend at Shell?",
        "2026-12",
        user_id=USER_ID,
    )

    summary = reply["summary"]
    assert summary["expenses"] == "77.50"
    assert {entry["counterparty"] for entry in summary["entries"]} == {
        "Shell Station",
        "Shell Select",
    }
    assert summary["category_breakdown"] == [
        _breakdown_row("fuel", "65.50", 2),
        _breakdown_row("groceries", "12.00", 1),
    ]
    assert "filters" not in summary
    shown = model.payloads[-1]["summary"]
    assert shown["filters"] == {"vendor": "shell", "category": None, "categories": None}
    assert shown["expenses"] == "77.50"
    assert shown["category_breakdown"] == summary["category_breakdown"]
    assert "summary.filters" in model.systems[-1]
    assert "Never add up, subtract," in model.systems[-1]


@pytest.mark.parametrize(
    "arguments",
    [
        {"month": None, "category": None},
        {"month": None, "category": None, "categories": ["fuel", "groceries"]},
    ],
)
def test_several_categories_are_totalled_together_in_sql(arguments):
    model = _SummarySpy(arguments)

    reply = ask.answer_question(
        _fake_entries_pool(_spending_rows()),
        Settings(_env_file=None, currency="USD"),
        model,
        FixtureEmbedder(),
        "How much did I spend on fuel and groceries?",
        "2026-12",
        user_id=USER_ID,
    )

    summary = reply["summary"]
    assert summary["all_time"] is True
    assert summary["expenses"] == "194.50"
    assert summary["category_breakdown"] == [
        _breakdown_row("fuel", "102.50", 3),
        _breakdown_row("groceries", "92.00", 2),
    ]
    assert model.payloads[-1]["summary"]["filters"] == {
        "vendor": None,
        "category": None,
        "categories": ["fuel", "groceries"],
    }


def test_a_narrower_category_the_model_chose_is_kept():
    model = _SummarySpy({"month": None, "category": "fuel"})

    reply = ask.answer_question(
        _fake_entries_pool(_spending_rows()),
        Settings(_env_file=None, currency="USD"),
        model,
        FixtureEmbedder(),
        "How much did I spend on fuel and groceries?",
        "2026-12",
        user_id=USER_ID,
    )

    assert reply["route"] == "model_tools"
    assert reply["summary"]["expenses"] == "102.50"
    # The model sees which category its total covers, so it can say groceries is missing.
    assert model.payloads[-1]["summary"]["filters"] == {
        "vendor": None,
        "category": "fuel",
        "categories": None,
    }


@pytest.mark.parametrize(
    ("question", "category"),
    [
        ("How much did I spend on fuel and not on groceries?", "fuel"),
        ("How much did I spend on travel excluding fuel and dining?", "travel"),
        ("How much did I spend on groceries, but not dining?", "groceries"),
    ],
)
def test_excluded_categories_never_widen_the_models_category(question, category):
    plan = ask.validated_plan(
        [ToolCall("summarize_ledger", {"month": None, "category": category})], question
    )
    assert plan.summary == ask.SummaryArgs(category=category)


def test_fixture_answer_quotes_the_combined_category_total():
    reply = ask.answer_question(
        _fake_entries_pool(_spending_rows()),
        Settings(_env_file=None, currency="USD", llm_provider="fixture"),
        FixtureProvider(),
        FixtureEmbedder(),
        "How much did I spend on fuel and groceries?",
        "2026-12",
        user_id=USER_ID,
    )
    assert reply["summary"]["expenses"] == "194.50"
    assert "194.50" in reply["answer"]


def test_summary_tool_arguments_fold_category_lists():
    question = "How much did I spend on fuel and groceries in total?"
    several = ask.validated_plan(
        [
            ToolCall(
                "summarize_ledger",
                {"scope": "all_time", "month": None, "categories": "Fuel, groceries, fuel"},
            )
        ],
        question,
    )
    assert several.summary == ask.SummaryArgs(
        scope="all_time", categories=["fuel", "groceries"]
    )

    one_named = ask.validated_plan(
        [ToolCall("summarize_ledger", {"month": None, "categories": ["fuel", "travel"]})],
        "How much did I spend on fuel?",
    )
    assert one_named.summary == ask.SummaryArgs(category="fuel")


@pytest.mark.parametrize(
    ("question", "vendor"),
    [
        ("How much did I spend at Shell Dec 2025?", "shell"),
        ("How much did I spend at 7-Eleven", "7-eleven"),
        ("How much income from Acme Studio?", "acme studio"),
        ("spending from Jan 2026 to Mar 2026", None),
        ("How much did I spend from Dec 1 to Dec 15?", None),
        ("income from Jan", None),
        ("How much did I pay Q1 taxes", None),
        ("How much did I spend from Monday", None),
    ],
)
def test_vendor_filter_is_never_a_period(question, vendor):
    counterparties = ("Shell Station", "7-Eleven", "Acme Studio", "Monday Cafe", "Jan's Deli")
    calls = FixtureProvider().choose_tools(question, "2026-12", [])
    model_vendor = next(
        (call.arguments["vendor"] for call in calls if call.name == "summarize_ledger"), None
    )
    assert ask.choose_vendor(model_vendor, question, [], counterparties).name == vendor


def test_unpaid_focus_recomputes_the_category_breakdown_from_open_entries():
    def bill(category: str, amount: str, day: str, *, paid: bool) -> dict:
        return {
            "direction": "expense",
            "status": "paid" if paid else "open",
            "category": category,
            "base_amount": amount,
            "issued_on": day,
            "paid_on": day if paid else None,
        }

    entries = [
        bill("fuel", "50.00", "2026-05-01", paid=True),
        bill("Hosting", "20.00", "2026-05-03", paid=False),
        bill("software", "9.99", "2026-06-03", paid=False),
    ]
    summary = {
        "currency": "USD",
        "all_time": True,
        "income": "0.00",
        "expenses": "50.00",
        "open_income": "0.00",
        "open_expenses": "29.99",
        "entries": entries,
        "category_breakdown": [
            _breakdown_row("fuel", "50.00", 1),
            {**_breakdown_row("hosting", "0.00", 1), "open_expenses": "20.00"},
            {**_breakdown_row("software", "0.00", 1), "open_expenses": "9.99"},
        ],
    }

    narrowed = ask._filter_summary_for_question(summary, "What are my unpaid bills?")

    assert (narrowed["expenses"], narrowed["open_expenses"]) == ("0.00", "29.99")
    assert narrowed["category_breakdown"] == [
        {**_breakdown_row("hosting", "0.00", 1), "open_expenses": "20.00"},
        {**_breakdown_row("software", "0.00", 1), "open_expenses": "9.99"},
    ]
