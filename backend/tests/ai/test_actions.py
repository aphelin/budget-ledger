"""Unit tests for deterministic Copilot ledger actions."""

from datetime import date
from unittest.mock import Mock
from uuid import uuid4

from ledger import actions, ask
from ledger.actions import matchers
from ledger.categorize import infer_category
from ledger.config import Settings
from ledger.providers import FixtureEmbedder, ToolCall
from tests.ai.fakes import USER_ID, ScriptedLLM, empty_pool

ADOBE_ID = str(uuid4())
HETZNER_ID = str(uuid4())
VERVE_ID = str(uuid4())
LIDL_ID = str(uuid4())
DOC_ID = str(uuid4())


def _sample_summary():
    return {
        "month": "2026-12",
        "start_date": "2026-12-01",
        "end_date": "2026-12-31",
        "range_label": "December 2026",
        "currency": "USD",
        "income": "4350.00",
        "expenses": "1964.53",
        "open_income": "1150.00",
        "open_expenses": "148.28",
        "entries": [
            {
                "id": ADOBE_ID,
                "document_id": DOC_ID,
                "counterparty": "Adobe",
                "reference": "ADB-2026-12",
                "direction": "expense",
                "status": "open",
                "category": "software",
                "amount": "84.99",
                "currency": "USD",
                "base_amount": "84.99",
                "base_currency": "USD",
                "issued_on": "2026-12-03",
                "paid_on": None,
                "description": "Creative Cloud monthly",
                "evidence": None,
            },
            {
                "id": HETZNER_ID,
                "document_id": DOC_ID,
                "counterparty": "Hetzner",
                "reference": "HTZ-2026-12",
                "direction": "expense",
                "status": "open",
                "category": "hosting",
                "amount": "58.60",
                "currency": "EUR",
                "base_amount": "63.29",
                "base_currency": "USD",
                "issued_on": "2026-12-03",
                "paid_on": None,
                "description": "Cloud servers",
                "evidence": None,
            },
            {
                "id": VERVE_ID,
                "document_id": DOC_ID,
                "counterparty": "Verve Media",
                "reference": "VRV-2026-12",
                "direction": "income",
                "status": "open",
                "category": "freelance",
                "amount": "1150.00",
                "currency": "USD",
                "base_amount": "1150.00",
                "base_currency": "USD",
                "issued_on": "2026-12-03",
                "paid_on": None,
                "description": "Brand retainer",
                "evidence": None,
            },
            {
                "id": LIDL_ID,
                "document_id": DOC_ID,
                "counterparty": "Lidl",
                "reference": "LDL-2026-12",
                "direction": "expense",
                "status": "paid",
                "category": "groceries",
                "amount": "86.45",
                "currency": "EUR",
                "base_amount": "93.37",
                "base_currency": "USD",
                "issued_on": "2026-12-18",
                "paid_on": "2026-12-18",
                "description": "Weekly groceries",
                "evidence": None,
            },
        ],
    }


def _patch_summaries(monkeypatch):
    summary = _sample_summary()
    monkeypatch.setattr(matchers, "summarize", Mock(return_value=summary))
    monkeypatch.setattr(matchers, "summarize_range", Mock(return_value=summary))
    monkeypatch.setattr(matchers, "summarize_all_time", Mock(return_value=summary))


def test_read_questions_never_trigger_actions(monkeypatch):
    _patch_summaries(monkeypatch)
    for question in (
        "Any unpaid bills?",
        "Did I pay Adobe?",
        "How much did I spend on groceries?",
        "What is my software budget?",
        "Show me Adobe invoices",
    ):
        assert actions.plan_proposed_action(empty_pool(), question, "2026-12", user_id=USER_ID) is None


def test_mark_single_and_multiple_bills_paid(monkeypatch):
    _patch_summaries(monkeypatch)

    single = actions.plan_proposed_action(
        empty_pool(), "Mark Adobe as paid on 2026-12-05", "2026-12", user_id=USER_ID,
    )
    assert single is not None
    assert len(single["proposed_actions"]) == 1
    act = single["proposed_actions"][0]
    assert act["action_type"] == "mark_paid"
    assert act["entry_id"] == ADOBE_ID
    assert act["status"] == "paid"
    assert act["paid_on"] == "2026-12-05"

    multi = actions.plan_proposed_action(
        empty_pool(), "Mark Adobe and Hetzner as paid", "2026-12", user_id=USER_ID,
    )
    assert multi is not None
    assert [a["entry_id"] for a in multi["proposed_actions"]] == [ADOBE_ID, HETZNER_ID]

    bulk = actions.plan_proposed_action(
        empty_pool(), "Mark all unpaid bills as paid", "2026-12", user_id=USER_ID,
    )
    assert bulk is not None
    assert [a["entry_id"] for a in bulk["proposed_actions"]] == [ADOBE_ID, HETZNER_ID]

    already = actions.plan_proposed_action(
        empty_pool(), "Mark Lidl as paid", "2026-12", user_id=USER_ID,
    )
    assert already is not None
    assert already["proposed_actions"] == []
    assert "already marked as paid" in already["answer"]

    pronoun = actions.plan_proposed_action(
        empty_pool(),
        "Mark it as paid",
        "2026-12",
        history=[{"role": "assistant", "content": "Adobe ($84.99) is currently open."}],
        user_id=USER_ID,
    )
    assert pronoun is not None
    assert [a["entry_id"] for a in pronoun["proposed_actions"]] == [ADOBE_ID]


def test_reopen_update_delete_budget_and_create_actions(monkeypatch):
    _patch_summaries(monkeypatch)

    reopen = actions.plan_proposed_action(
        empty_pool(), "Mark Lidl as unpaid", "2026-12", user_id=USER_ID,
    )
    assert reopen is not None
    assert reopen["proposed_actions"][0]["action_type"] == "mark_open"
    assert reopen["proposed_actions"][0]["entry_id"] == LIDL_ID
    assert reopen["proposed_actions"][0]["paid_on"] is None

    recat = actions.plan_proposed_action(
        empty_pool(), "Change Adobe category to hosting", "2026-12", user_id=USER_ID,
    )
    assert recat is not None
    assert recat["proposed_actions"][0]["action_type"] == "update_entry"
    assert recat["proposed_actions"][0]["category"] == "hosting"

    reprice = actions.plan_proposed_action(
        empty_pool(), "Update Adobe amount to $95.00", "2026-12", user_id=USER_ID,
    )
    assert reprice is not None
    assert reprice["proposed_actions"][0]["action_type"] == "update_entry"
    assert reprice["proposed_actions"][0]["amount"] == "95.00"

    delete = actions.plan_proposed_action(
        empty_pool(), "Delete Adobe entry", "2026-12", user_id=USER_ID,
    )
    assert delete is not None
    assert delete["proposed_actions"][0]["action_type"] == "delete_entry"
    assert delete["proposed_actions"][0]["entry_id"] == ADOBE_ID

    budget = actions.plan_proposed_action(
        empty_pool(), "Set groceries budget to $400", "2026-12", user_id=USER_ID,
    )
    assert budget is not None
    assert budget["proposed_actions"][0]["action_type"] == "set_budget"
    assert budget["proposed_actions"][0]["category"] == "groceries"
    assert budget["proposed_actions"][0]["monthly_limit"] == "400.00"

    create = actions.plan_proposed_action(
        empty_pool(), "Add $18.50 coffee expense at Blue Bottle on 2026-12-06", "2026-12",
        user_id=USER_ID,
    )
    assert create is not None
    created_act = create["proposed_actions"][0]
    assert created_act["action_type"] == "create_entry"
    assert created_act["amount"] == "18.50"
    assert created_act["currency"] == "USD"
    assert created_act["counterparty"] == "Blue Bottle"
    assert created_act["issued_on"] == date(2026, 12, 6).isoformat()


def test_llm_propose_ledger_action_tool_edits_multiple_document_fields(monkeypatch):
    _patch_summaries(monkeypatch)

    class ActionToolProvider(ScriptedLLM):
        def choose_tools(
            self, question, month, tools, *, history=None, period_label=None, categories=None
        ):
            assert any(tool.name == "propose_ledger_action" for tool in tools)
            return [
                ToolCall(
                    "propose_ledger_action",
                    {
                        "action_type": "update_entry",
                        "target_query": "Adobe",
                        "counterparty": "Adobe Creative Cloud",
                        "description": "Team CC annual plan",
                        "amount": "99.00",
                        "issued_on": "2026-12-01",
                    },
                )
            ]

    reply = ask.answer_question(
        empty_pool(),
        Settings(_env_file=None, llm_provider="ollama", currency="USD"),
        ActionToolProvider(),
        FixtureEmbedder(),
        "hey can you rename Adobe to Adobe Creative Cloud, update description to Team CC annual plan, amount $99, issued 2026-12-01?",
        "2026-12",
        user_id=USER_ID,
    )
    assert len(reply["proposed_actions"]) == 1
    act = reply["proposed_actions"][0]
    assert act["action_type"] == "update_entry"
    assert act["entry_id"] == ADOBE_ID
    assert act["counterparty"] == "Adobe Creative Cloud"
    assert act["description"] == "Team CC annual plan"
    assert act["amount"] == "99.00"
    assert act["issued_on"] == "2026-12-01"
    assert "Vendor:" in act["change_summary"]
    assert "Description" in act["change_summary"]
    assert "Amount:" in act["change_summary"]


def test_freeform_create_entry_routes_to_llm_first_not_regex(monkeypatch):
    _patch_summaries(monkeypatch)
    seen_questions: list[str] = []

    class CreateEntryProvider(ScriptedLLM):
        def choose_tools(
            self, question, month, tools, *, history=None, period_label=None, categories=None
        ):
            seen_questions.append(question)
            return [
                ToolCall(
                    "propose_ledger_action",
                    {
                        "action_type": "create_entry",
                        "counterparty": "Wissoli Petroleum",
                        "description": "Wissoli Petroleum fuel",
                        "category": "fuel",
                        "direction": "expense",
                        "status": "paid",
                        "amount": "400",
                        "currency": "GEL",
                        "issued_on": "2026-12-06",
                        "paid_on": "2026-12-06",
                    },
                )
            ]

    prompt = "add new recor, basically I paid 400GEL for wissoli petroleum at 6dec"
    reply = ask.answer_question(
        empty_pool(),
        Settings(_env_file=None, llm_provider="cerebras", currency="USD"),
        CreateEntryProvider(),
        FixtureEmbedder(),
        prompt,
        "2026-12",
        user_id=USER_ID,
    )
    assert seen_questions == [prompt]
    assert len(reply["proposed_actions"]) == 1
    act = reply["proposed_actions"][0]
    assert act["action_type"] == "create_entry"
    assert act["counterparty"] == "Wissoli Petroleum"
    assert act["category"] == "fuel"
    assert act["amount"] == "400.00"
    assert act["currency"] == "GEL"
    assert act["issued_on"] == "2026-12-06"
    assert act["paid_on"] == "2026-12-06"


def test_fallback_parser_and_categorizer_handle_wissoli_petroleum_and_shorthand_date(monkeypatch):
    _patch_summaries(monkeypatch)
    assert infer_category("Wissoli Petroleum", None, "expense") == "fuel"
    assert infer_category("wissoli petroleum", "fuel payment", "expense") == "fuel"

    reply = actions.plan_proposed_action(
        empty_pool(),
        "add new recor, basically I paid 400GEL for wissoli petroleum at 6dec",
        "2026-12",
        user_id=USER_ID,
    )
    assert reply is not None
    assert len(reply["proposed_actions"]) == 1
    act = reply["proposed_actions"][0]
    assert act["action_type"] == "create_entry"
    assert act["counterparty"] == "Wissoli Petroleum"
    assert act["category"] == "fuel"
    assert act["amount"] == "400.00"
    assert act["currency"] == "GEL"
    assert act["issued_on"] == "2026-12-06"
    assert act["paid_on"] == "2026-12-06"


def test_followup_its_fuel_refines_unsaved_create_draft(monkeypatch):
    _patch_summaries(monkeypatch)
    history = [
        {
            "role": "user",
            "content": "add new recor, basically I paid 400GEL for wissoli petroleum at 6dec",
        },
        {
            "role": "assistant",
            "content": (
                "Ready to add a paid expense for Wissoli Petroleum (GEL 400.00, other, 2026-12-06).\n"
                "[Proposed action (cancelled): type=create_entry | counterparty=Wissoli Petroleum "
                "| amount=400.00 | currency=GEL | category=other | direction=expense | status=paid "
                "| issued_on=2026-12-06 | paid_on=2026-12-06 | description=Wissoli Petroleum]"
            ),
        },
        {
            "role": "assistant",
            "content": "Cancelled. No changes were made to your ledger.",
        },
    ]

    # Case 1: LLM calls update_entry targeting the unsaved draft
    via_update = actions.resolve_action_plan(
        empty_pool(),
        actions.ActionPlanArgs(action_type="update_entry", category="fuel"),
        "2026-12",
        history=history,
        user_id=USER_ID,
    )
    assert len(via_update["proposed_actions"]) == 1
    act1 = via_update["proposed_actions"][0]
    assert act1["action_type"] == "create_entry"
    assert act1["counterparty"] == "Wissoli Petroleum"
    assert act1["category"] == "fuel"
    assert act1["amount"] == "400.00"
    assert act1["currency"] == "GEL"
    assert act1["issued_on"] == "2026-12-06"

    # Case 2: Fallback handles "its fuel" even if a small model omits tool calls
    via_fallback = actions.plan_proposed_action(
        empty_pool(), "its fuel", "2026-12", history=history,
        user_id=USER_ID,
    )
    assert via_fallback is not None
    assert len(via_fallback["proposed_actions"]) == 1
    assert via_fallback["proposed_actions"][0]["category"] == "fuel"
    assert via_fallback["proposed_actions"][0]["counterparty"] == "Wissoli Petroleum"


def test_action_tool_schema_is_strict_provider_compatible():
    tool = next(t for t in ask.TOOLS if t.name == "propose_ledger_action")
    params = tool.parameters
    assert params["additionalProperties"] is False
    assert set(params["required"]) == set(params["properties"])
    for prop in params["properties"].values():
        assert "default" not in prop


def test_cancelled_draft_never_hijacks_unrelated_update_or_create(monkeypatch):
    _patch_summaries(monkeypatch)
    cancelled_history = [
        {
            "role": "user",
            "content": "add 400GEL for wissoli petroleum at 6dec",
        },
        {
            "role": "assistant",
            "content": (
                "Ready to add a paid expense for Wissoli Petroleum (GEL 400.00, fuel, 2026-12-06).\n"
                "[Proposed action (cancelled): type=create_entry | counterparty=Wissoli Petroleum "
                "| amount=400.00 | currency=GEL | category=fuel | direction=expense | status=paid "
                "| issued_on=2026-12-06 | paid_on=2026-12-06 | description=Wissoli Petroleum]"
            ),
        },
        {
            "role": "assistant",
            "content": "Cancelled. No changes were made to your ledger.",
        },
    ]

    # Unrelated update_entry for a vendor not in DB must NOT hijack cancelled Wissoli draft.
    unrelated_update = actions.resolve_action_plan(
        empty_pool(),
        actions.ActionPlanArgs(
            action_type="update_entry",
            target_query="Netflix",
            category="entertainment",
        ),
        "2026-12",
        history=cancelled_history,
        user_id=USER_ID,
    )
    assert unrelated_update["proposed_actions"] == []
    assert "Netflix" in unrelated_update["answer"]
    assert "Wissoli" not in unrelated_update["answer"]

    # Fresh create_entry naming a different counterparty without amount must NOT steal 400 GEL from cancelled Wissoli.
    unrelated_create = actions.resolve_action_plan(
        empty_pool(),
        actions.ActionPlanArgs(
            action_type="create_entry",
            counterparty="Starbucks",
            category="dining",
        ),
        "2026-12",
        history=cancelled_history,
        user_id=USER_ID,
    )
    assert unrelated_create["proposed_actions"] == []
    assert "amount" in unrelated_create["answer"].lower()
    assert "Wissoli" not in unrelated_create["answer"]

    # After conversation moves on to another assistant message, stale cancelled draft is ignored even for pronouns.
    moved_on_history = [
        *cancelled_history,
        {"role": "user", "content": "Any unpaid bills?"},
        {"role": "assistant", "content": "Adobe ($84.99) is currently open."},
    ]
    pronoun_update = actions.resolve_action_plan(
        empty_pool(),
        actions.ActionPlanArgs(action_type="update_entry", target_query="it", category="hosting"),
        "2026-12",
        history=moved_on_history,
        user_id=USER_ID,
    )
    assert len(pronoun_update["proposed_actions"]) == 1
    assert pronoun_update["proposed_actions"][0]["action_type"] == "update_entry"
    assert pronoun_update["proposed_actions"][0]["entry_id"] == ADOBE_ID
    assert pronoun_update["proposed_actions"][0]["category"] == "hosting"


def test_marker_parsing_handles_json_and_escaped_pipes_and_brackets(monkeypatch):
    _patch_summaries(monkeypatch)

    json_history = [
        {
            "role": "assistant",
            "content": (
                "Ready to add entry.\n"
                '[Proposed action (pending): {"type": "create_entry", '
                '"counterparty": "Smith | Jones [LLC]", "amount": "125.00", "currency": "USD", '
                '"category": "services", "direction": "expense", "status": "paid", '
                '"issued_on": "2026-12-06", "paid_on": "2026-12-06", '
                '"description": "Retainer [Q4] | Phase 1"}]'
            ),
        }
    ]
    draft_json = matchers._extract_recent_draft_from_history(json_history)
    assert draft_json is not None
    assert draft_json["_state"] == "pending"
    assert draft_json["counterparty"] == "Smith | Jones [LLC]"
    assert draft_json["description"] == "Retainer [Q4] | Phase 1"
    assert draft_json["amount"] == "125.00"

    escaped_history = [
        {
            "role": "assistant",
            "content": (
                "[Proposed action (cancelled): type=create_entry | counterparty=Alpha \\| Beta "
                "| amount=75.00 | currency=EUR | category=other | direction=expense | status=paid "
                "| issued_on=2026-12-06 | paid_on=2026-12-06 | description=Invoice \\[2026\\]]"
            ),
        }
    ]
    draft_escaped = matchers._extract_recent_draft_from_history(escaped_history)
    assert draft_escaped is not None
    assert draft_escaped["_state"] == "cancelled"
    assert draft_escaped["counterparty"] == "Alpha | Beta"
    assert draft_escaped["description"] == "Invoice [2026]"
    assert draft_escaped["amount"] == "75.00"


def test_amount_token_regex_and_case_insensitive_currencies_and_flexible_dates(monkeypatch):
    _patch_summaries(monkeypatch)

    # Shorthand date before amount must NOT match "6dec" as amount 6 + currency DEC.
    create_dec = actions.plan_proposed_action(
        empty_pool(), "Add 6dec $50 fuel at Shell", "2026-12",
        user_id=USER_ID,
    )
    assert create_dec is not None
    act = create_dec["proposed_actions"][0]
    assert act["amount"] == "50.00"
    assert act["currency"] == "USD"
    assert act["issued_on"] == "2026-12-06"

    # Case-insensitive code_before ("usd 50", "gel 400")
    create_lower_usd = actions.plan_proposed_action(
        empty_pool(), "Add usd 50 groceries at Carrefour on 05/12/2026", "2026-12",
        user_id=USER_ID,
    )
    assert create_lower_usd is not None
    act_usd = create_lower_usd["proposed_actions"][0]
    assert act_usd["amount"] == "50.00"
    assert act_usd["currency"] == "USD"
    assert act_usd["issued_on"] == "2026-12-05"

    create_lower_gel = actions.plan_proposed_action(
        empty_pool(), "Add gel 400 fuel at Wissoli on 06.12.2026", "2026-12",
        user_id=USER_ID,
    )
    assert create_lower_gel is not None
    act_gel = create_lower_gel["proposed_actions"][0]
    assert act_gel["amount"] == "400.00"
    assert act_gel["currency"] == "GEL"
    assert act_gel["issued_on"] == "2026-12-06"

    # "on Dec 5" in _MARK_PAID_RE
    mark_dec = actions.plan_proposed_action(
        empty_pool(), "Mark Adobe as paid on Dec 5", "2026-12", user_id=USER_ID,
    )
    assert mark_dec is not None
    assert mark_dec["proposed_actions"][0]["entry_id"] == ADOBE_ID
    assert mark_dec["proposed_actions"][0]["paid_on"] == "2026-12-05"

    pay_dmy = actions.plan_proposed_action(
        empty_pool(), "Pay Adobe on 05/12/2026", "2026-12", user_id=USER_ID,
    )
    assert pay_dmy is not None
    assert pay_dmy["proposed_actions"][0]["paid_on"] == "2026-12-05"


def test_open_status_clears_paid_on_and_mark_open_guards_already_open(monkeypatch):
    _patch_summaries(monkeypatch)

    # Guard mark_open when entry (Adobe) is already open (both deterministic and LLM resolve paths).
    det_open = actions.plan_proposed_action(
        empty_pool(), "Mark Adobe as unpaid", "2026-12", user_id=USER_ID,
    )
    assert det_open is not None
    assert det_open["proposed_actions"] == []
    assert "already marked as open" in det_open["answer"].lower()

    llm_open = actions.resolve_action_plan(
        empty_pool(),
        actions.ActionPlanArgs(action_type="mark_open", target_query="Adobe"),
        "2026-12",
        user_id=USER_ID,
    )
    assert llm_open["proposed_actions"] == []
    assert "already marked as open" in llm_open["answer"].lower()

    # Transitioning Lidl from paid -> open clears paid_on even if LLM passes a stale paid_on.
    to_open = actions.resolve_action_plan(
        empty_pool(),
        actions.ActionPlanArgs(
            action_type="update_entry",
            target_query="Lidl",
            status="open",
            paid_on="2026-12-18",
        ),
        "2026-12",
        user_id=USER_ID,
    )
    assert len(to_open["proposed_actions"]) == 1
    assert to_open["proposed_actions"][0]["status"] == "open"
    assert to_open["proposed_actions"][0]["paid_on"] is None

    # Keeping Adobe open while updating amount NEVER emits paid_on != None even if paid_on was passed.
    stay_open = actions.resolve_action_plan(
        empty_pool(),
        actions.ActionPlanArgs(
            action_type="update_entry",
            target_query="Adobe",
            amount="99.00",
            paid_on="2026-12-10",
        ),
        "2026-12",
        user_id=USER_ID,
    )
    assert len(stay_open["proposed_actions"]) == 1
    assert stay_open["proposed_actions"][0]["status"] == "open"
    assert stay_open["proposed_actions"][0]["paid_on"] is None


def test_split_targets_preserves_ampersand_vendors_income_keywords_and_currencies(monkeypatch):
    _patch_summaries(monkeypatch)

    assert matchers._split_targets("AT&T") == ["AT&T"]
    assert matchers._split_targets("AT&T and Adobe") == ["AT&T", "Adobe"]
    assert matchers._split_targets("Adobe & Hetzner") == ["Adobe", "Hetzner"]

    # Income keywords: refund, cashback, dividend
    refund = actions.plan_proposed_action(
        empty_pool(), "Add $25 refund from Amazon", "2026-12", user_id=USER_ID,
    )
    assert refund is not None
    assert refund["proposed_actions"][0]["direction"] == "income"
    assert refund["proposed_actions"][0]["category"] == "refund"

    cashback = actions.plan_proposed_action(
        empty_pool(), "Log $12 cashback from Chase", "2026-12", user_id=USER_ID,
    )
    assert cashback is not None
    assert cashback["proposed_actions"][0]["direction"] == "income"
    assert cashback["proposed_actions"][0]["category"] == "refund"

    dividend = actions.plan_proposed_action(
        empty_pool(), "Record $150 dividend from Vanguard", "2026-12", user_id=USER_ID,
    )
    assert dividend is not None
    assert dividend["proposed_actions"][0]["direction"] == "income"
    assert dividend["proposed_actions"][0]["category"] == "dividends"

    # Explicit currency on update_entry amount & set_budget
    reprice_eur_sym = actions.plan_proposed_action(
        empty_pool(), "Update Adobe amount to €95", "2026-12", user_id=USER_ID,
    )
    assert reprice_eur_sym is not None
    assert reprice_eur_sym["proposed_actions"][0]["amount"] == "95.00"
    assert reprice_eur_sym["proposed_actions"][0]["currency"] == "EUR"

    reprice_eur_code = actions.plan_proposed_action(
        empty_pool(), "Update Adobe amount to 95 EUR", "2026-12", user_id=USER_ID,
    )
    assert reprice_eur_code is not None
    assert reprice_eur_code["proposed_actions"][0]["amount"] == "95.00"
    assert reprice_eur_code["proposed_actions"][0]["currency"] == "EUR"

    budget_eur = actions.plan_proposed_action(
        empty_pool(), "Set groceries budget to €400", "2026-12", user_id=USER_ID,
    )
    assert budget_eur is not None
    assert budget_eur["proposed_actions"][0]["monthly_limit"] == "400.00"
    assert budget_eur["proposed_actions"][0]["currency"] == "EUR"

    budget_gel = actions.plan_proposed_action(
        empty_pool(), "Set groceries budget to 400 GEL", "2026-12", user_id=USER_ID,
    )
    assert budget_gel is not None
    assert budget_gel["proposed_actions"][0]["monthly_limit"] == "400.00"
    assert budget_gel["proposed_actions"][0]["currency"] == "GEL"



