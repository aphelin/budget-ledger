import json
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from ledger import providers
from ledger.config import Settings
from ledger.providers import (
    DEFAULT_MODELS,
    VECTOR_DIMENSIONS,
    AnthropicProvider,
    CerebrasProvider,
    FixtureEmbedder,
    FixtureProvider,
    LLMProvider,
    ModelError,
    ModelProvider,
    Narrative,
    OllamaEmbedder,
    OllamaProvider,
    OpenAIProvider,
    TokenBudgetExceededError,
    Tool,
    ToolCall,
    build_embedder,
    build_provider,
    fields,
)
from ledger.schemas import DraftValues

INVOICE = """Direction: expense
Status: paid
Vendor: Northstar Software
Invoice number: INV-1042
Total: EUR 120.00
Category: software
Invoice date: 2026-05-01
Payment date: 2026-05-10
Description: Annual design tool subscription
"""
TOOL = Tool(
    "search_documents",
    "Find evidence",
    {
        "type": "object",
        "properties": {"query": {"type": "string"}},
        "required": ["query"],
        "additionalProperties": False,
    },
)


def test_default_and_explicit_cloud_providers():
    local = Settings(_env_file=None, llm_provider="ollama", llm_model=None)
    assert isinstance(build_provider(local), OllamaProvider)
    assert build_provider(local).model == "qwen3.5:4b"
    assert build_embedder(local).model == "embeddinggemma"
    for name, missing_key, model_type in [
        ("cerebras", "cerebras_api_key", CerebrasProvider),
        ("openai", "openai_api_key", OpenAIProvider),
        ("anthropic", "anthropic_api_key", AnthropicProvider),
    ]:
        settings = Settings(_env_file=None, llm_provider=name, **{missing_key: None})
        with pytest.raises(ModelError, match="Configure an API key"):
            build_provider(settings)
        settings = settings.model_copy(
            update={missing_key: "fixture-key", "llm_model": "explicit-model"}
        )
        model = build_provider(settings)
        assert isinstance(model, model_type)
        assert model.model == "explicit-model"
        assert isinstance(build_embedder(settings), OllamaEmbedder)


def test_fixture_models_have_expected_fields_and_repeatable_vectors():
    local = Settings(_env_file=None, llm_provider="fixture")
    draft = build_provider(local).extract(INVOICE)
    assert isinstance(build_provider(local), FixtureProvider)
    assert draft.reference == "INV-1042"
    assert draft.amount == Decimal("120.00")
    assert draft.counterparty == "Northstar Software"
    assert draft.paid_on == date(2026, 5, 10)
    assert draft.currency == "EUR"

    embedder = build_embedder(local)
    assert isinstance(embedder, FixtureEmbedder)
    doc, query = embedder.embed(
        [
            "title: Invoice | text: Northstar software",
            "task: search result | query: Northstar software",
        ]
    )
    assert len(doc) == VECTOR_DIMENSIONS
    assert doc == query
    assert doc != embedder.embed(["flower subscription"])[0]


def test_ollama_sends_json_schema_and_normalizes_tool_calls(monkeypatch):
    raw = FixtureProvider().extract(INVOICE)
    post = Mock(
        side_effect=[
            _response({"message": {"content": raw.model_dump_json()}}),
            _response(
                {
                    "message": {
                        "tool_calls": [
                            {"function": {"name": TOOL.name, "arguments": {"query": "INV-1042"}}},
                            {"function": {"name": TOOL.name, "arguments": "malformed"}},
                        ]
                    }
                }
            ),
        ]
    )
    monkeypatch.setattr(httpx, "post", post)
    model = OllamaProvider("http://ollama:11434/", "fixture-model")
    assert model.extract(INVOICE) == raw
    assert model.choose_tools("Invoice INV-1042", "2026-05", [TOOL]) == [
        ToolCall("search_documents", {"query": "INV-1042"})
    ]
    schema_call, tool_call = post.call_args_list
    assert schema_call.args[0] == "http://ollama:11434/api/chat"
    expected = DraftValues.model_json_schema()
    expected["required"] = list(expected["properties"])
    assert schema_call.kwargs["json"]["format"] == expected
    assert json.dumps(expected) in schema_call.kwargs["json"]["messages"][0]["content"]
    assert schema_call.kwargs["json"]["stream"] is False
    assert schema_call.kwargs["json"]["options"]["num_ctx"] == 4096
    assert tool_call.kwargs["json"]["tools"] == [TOOL.ollama()]


def test_ollama_embedding_shape_is_checked(monkeypatch):
    good = [0.1] * VECTOR_DIMENSIONS
    embedder = OllamaEmbedder("http://localhost:11434", "embeddinggemma")
    requests = Mock(
        side_effect=[
            _response({"embeddings": [good]}),
            _response({"embeddings": [good[:-1]]}),
        ]
    )
    monkeypatch.setattr(httpx, "post", requests)
    assert embedder.embed([]) == []
    assert embedder.embed(["sample"]) == [good]
    assert requests.call_args.args[0].endswith("/api/embed")
    with pytest.raises(ModelError, match="unexpected shape"):
        embedder.embed(["sample"])


def test_optional_providers_preserve_shared_tool_and_extraction_contract():
    draft = FixtureProvider().extract(INVOICE)
    response_api = SimpleNamespace(
        parse=Mock(return_value=SimpleNamespace(output_parsed=draft)),
        create=Mock(
            return_value=SimpleNamespace(
                output=[
                    SimpleNamespace(type="reasoning"),
                    SimpleNamespace(
                        type="function_call",
                        name="search_documents",
                        arguments='{"query":"INV-1042"}',
                    ),
                ]
            )
        ),
    )
    message_api = SimpleNamespace(
        parse=Mock(return_value=SimpleNamespace(parsed_output=draft)),
        create=Mock(
            return_value=SimpleNamespace(
                content=[
                    SimpleNamespace(type="text"),
                    SimpleNamespace(
                        type="tool_use", name="search_documents", input={"query": "INV-1042"}
                    ),
                ]
            )
        ),
    )
    openai = OpenAIProvider("synthetic-openai", "test-openai")
    anthropic = AnthropicProvider("synthetic-anthropic", "test-anthropic")
    openai.client = SimpleNamespace(responses=response_api)
    anthropic.client = SimpleNamespace(messages=message_api)
    for model in (openai, anthropic):
        assert model.extract(INVOICE) == draft
        assert model.choose_tools("Invoice INV-1042", "2026-05", [TOOL]) == [
            ToolCall("search_documents", {"query": "INV-1042"})
        ]
    assert response_api.parse.call_args.kwargs["store"] is False
    assert response_api.create.call_args.kwargs["tools"][0]["parameters"] == TOOL.parameters
    assert message_api.parse.call_args.kwargs["output_format"] is DraftValues
    assert message_api.create.call_args.kwargs["tools"][0]["input_schema"] == TOOL.parameters


def _response(body: dict) -> httpx.Response:
    return httpx.Response(200, json=body, request=httpx.Request("POST", "http://localhost"))


def test_ollama_structured_recovers_messy_draft_and_citations(monkeypatch):
    messy_draft = {
        "direction": "bill",
        "status": "unpaid",
        "counterparty": "Acorn Hosting",
        "reference": "",
        "description": "Monthly hosting",
        "category": "hosting",
        "amount": "120,50",
        "currency": "€",
        "issued_on": "2026/05/08",
        "paid_on": "2026-05-09",
        "evidence": "Total: 120,50",
    }
    messy_narrative = {
        "answer": "  Found the hosting bill [1].  ",
        "citations": [1, True, 1, 2, 3, 4, 5, 6],
    }
    # Each malformed reply is re-asked once; these replies stay malformed, so they are coerced.
    post = Mock(
        side_effect=[
            _response({"message": {"content": json.dumps(messy_draft)}}),
            _response({"message": {"content": json.dumps(messy_draft)}}),
            _response({"message": {"content": json.dumps(messy_narrative)}}),
            _response({"message": {"content": json.dumps(messy_narrative)}}),
        ]
    )
    monkeypatch.setattr(httpx, "post", post)
    model = OllamaProvider("http://ollama:11434/", "qwen3.5:4b")
    extracted = model.extract("Acorn Hosting invoice")
    assert extracted.direction == "expense"
    assert extracted.status == "open"
    assert extracted.reference is None
    assert extracted.amount == Decimal("120.50")
    assert extracted.currency == "EUR"
    assert extracted.issued_on == date(2026, 5, 8)
    assert extracted.paid_on is None

    narrative = model.answer("What was hosting?", [{"number": 1, "excerpt": "Total"}], False)
    assert narrative.answer == "Found the hosting bill [1]."
    assert narrative.citations == [1, 2, 3, 4, 5]
    assert model.structured_outcomes == {"coerced": 2}


def test_settings_defaults_to_cerebras_only_when_key_configured(monkeypatch):
    for var in ("LLM_PROVIDER", "CEREBRAS_API_KEY", "LLM_MODEL"):
        monkeypatch.delenv(var, raising=False)

    no_key = Settings(_env_file=None)
    assert no_key.llm_provider == "ollama"

    with_key = Settings(_env_file=None, cerebras_api_key="csk-test-key")
    assert with_key.llm_provider == "cerebras"
    built = build_provider(with_key)
    assert isinstance(built, CerebrasProvider)
    assert built.model == DEFAULT_MODELS["cerebras"] == "qwen-3.8-27b"
    assert built.token_limit == 1_500_000
    assert built.tokens_used == 0
    assert isinstance(build_embedder(with_key), OllamaEmbedder)

    explicit_ollama = Settings(
        _env_file=None, llm_provider="ollama", cerebras_api_key="csk-test-key"
    )
    assert explicit_ollama.llm_provider == "ollama"
    assert isinstance(build_provider(explicit_ollama), OllamaProvider)

    explicit_fixture = Settings(
        _env_file=None, llm_provider="fixture", cerebras_api_key="csk-test-key"
    )
    assert explicit_fixture.llm_provider == "fixture"
    assert isinstance(build_provider(explicit_fixture), FixtureProvider)

    monkeypatch.setenv("LLM_PROVIDER", "")
    monkeypatch.setenv("CEREBRAS_API_KEY", "csk-env-key")
    from_env = Settings(_env_file=None)
    assert from_env.llm_provider == "cerebras"


def _cerebras_response(
    message: dict,
    usage: dict | None = None,
    status_code: int = 200,
) -> httpx.Response:
    body: dict = {"choices": [{"message": message}]}
    if usage is not None:
        body["usage"] = usage
    return httpx.Response(
        status_code,
        json=body,
        request=httpx.Request("POST", "https://api.cerebras.ai/v1/chat/completions"),
    )


def test_cerebras_extract_tools_answer_converse_and_token_tracking(monkeypatch):
    raw = FixtureProvider().extract(INVOICE)
    post = Mock(
        side_effect=[
            _cerebras_response(
                {"content": raw.model_dump_json()},
                usage={"prompt_tokens": 300, "completion_tokens": 120, "total_tokens": 420},
            ),
            _cerebras_response(
                {
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {
                                "name": TOOL.name,
                                "arguments": '{"query": "INV-1042"}',
                            },
                        },
                        {
                            "id": "call_2",
                            "type": "function",
                            "function": {"name": TOOL.name, "arguments": "not-json"},
                        },
                    ],
                },
                usage={"prompt_tokens": 200, "completion_tokens": 50},
            ),
            _cerebras_response(
                {"content": json.dumps({"answer": "Covered by receipt [1].", "citations": [1]})},
                usage={"prompt_tokens": 250, "completion_tokens": 30},
            ),
            _cerebras_response(
                {"content": json.dumps({"answer": "Hey! Doing great.", "citations": []})},
                usage={"prompt_tokens": 150, "completion_tokens": 20},
            ),
        ]
    )
    monkeypatch.setattr(httpx, "post", post)

    model = CerebrasProvider(
        "csk-secret",
        "qwen-3.8-27b",
        base_url="https://api.cerebras.ai/v1/",
        max_tokens=1_500_000,
    )

    assert model.extract(INVOICE) == raw
    assert model.tokens_used == 420

    assert model.choose_tools("Invoice INV-1042", "2026-05", [TOOL]) == [
        ToolCall("search_documents", {"query": "INV-1042"})
    ]
    assert model.tokens_used == 670

    narrative = model.answer("What is INV-1042?", [{"number": 1, "excerpt": "Total"}], False)
    assert narrative.answer == "Covered by receipt [1]."
    assert narrative.citations == [1]
    assert model.tokens_used == 950

    chat = model.converse("whats good", is_casual=True)
    assert chat.answer == "Hey! Doing great."
    assert chat.citations == []
    assert model.tokens_used == 1120

    extract_call, tool_call = post.call_args_list[:2]
    assert extract_call.args[0] == "https://api.cerebras.ai/v1/chat/completions"
    assert extract_call.kwargs["headers"]["Authorization"] == "Bearer csk-secret"
    extract_payload = extract_call.kwargs["json"]
    assert extract_payload["model"] == "qwen-3.8-27b"
    assert extract_payload["reasoning_effort"] == "none"
    assert extract_payload["response_format"]["type"] == "json_schema"
    schema_props = extract_payload["response_format"]["json_schema"]["schema"]["properties"]
    assert "minLength" not in json.dumps(schema_props)
    assert "maxLength" not in json.dumps(schema_props)

    tool_payload = tool_call.kwargs["json"]
    assert "response_format" not in tool_payload
    assert tool_payload["tool_choice"] == "auto"
    assert tool_payload["tools"][0]["function"]["name"] == TOOL.name


def test_cerebras_falls_back_to_json_object_and_sanitizes_messy_output(monkeypatch):
    bad_schema_resp = httpx.Response(
        400,
        json={"error": {"message": "json_schema not supported"}},
        request=httpx.Request("POST", "https://api.cerebras.ai/v1/chat/completions"),
    )
    messy_json = {
        "direction": "bill",
        "status": "unpaid",
        "counterparty": "Carrefour Market",
        "reference": "n/a",
        "description": "Weekly groceries",
        "category": "groceries",
        "amount": "2\u00a0400,50 €",
        "currency": "€",
        "issued_on": "15/05/2026",
        "paid_on": "2026-05-16",
        "evidence": "Total: 2 400,50 €",
    }
    fenced = f"<think>extracting invoice</think>\n```json\n{json.dumps(messy_json)}\n```"
    second_resp = _cerebras_response(
        {"content": json.dumps({"answer": "All clear.", "citations": []})},
        usage={"prompt_tokens": 100, "completion_tokens": 20},
    )
    messy_resp = _cerebras_response(
        {"content": fenced},
        usage={"prompt_tokens": 180, "completion_tokens": 70},
    )
    # The malformed draft is re-asked once and stays malformed, so it is coerced.
    post = Mock(side_effect=[bad_schema_resp, messy_resp, messy_resp, second_resp])
    monkeypatch.setattr(httpx, "post", post)

    model = CerebrasProvider("csk-secret", "llama3.3-70b")
    draft = model.extract("Carrefour receipt")
    assert draft.direction == "expense"
    assert draft.status == "open"
    assert draft.paid_on is None
    assert draft.reference is None
    assert draft.amount == Decimal("2400.50")
    assert draft.currency == "EUR"
    assert draft.issued_on == date(2026, 5, 15)
    assert model.tokens_used == 500
    assert model.structured_outcomes == {"coerced": 1}

    # Subsequent structured calls skip json_schema and use json_object directly.
    reply = model.converse("hey", is_casual=True)
    assert reply.answer == "All clear."
    assert len(post.call_args_list) == 4
    assert post.call_args_list[0].kwargs["json"]["response_format"]["type"] == "json_schema"
    for call in post.call_args_list[1:]:
        assert call.kwargs["json"]["response_format"] == {"type": "json_object"}


def test_cerebras_enforces_hard_token_budget(monkeypatch):
    post = Mock(
        return_value=_cerebras_response(
            {"content": json.dumps({"answer": "Done.", "citations": []})},
            usage={"prompt_tokens": 1_000_000, "completion_tokens": 500_000},
        )
    )
    monkeypatch.setattr(httpx, "post", post)

    model = CerebrasProvider("csk-secret", "qwen-3.8-27b", max_tokens=1_500_000)
    assert model.converse("hey", is_casual=True).answer == "Done."
    assert model.tokens_used == 1_500_000
    assert post.call_count == 1

    with pytest.raises(
        TokenBudgetExceededError,
        match=r"Cerebras token budget limit \(1,500,000 tokens\) reached\.",
    ):
        model.converse("another message", is_casual=True)
    # Also caught as ModelError and never issues another HTTP call.
    with pytest.raises(ModelError, match="1,500,000"):
        model.choose_tools("total spending", "2026-05", [TOOL])
    with pytest.raises(TokenBudgetExceededError):
        model.extract(INVOICE)
    assert post.call_count == 1


def test_cerebras_compact_summary_forwards_all_time_monthly_breakdown_and_truncation_meta(monkeypatch):
    seen_user_payloads: list[dict] = []

    def fake_post(url, **request):
        user_msg = request["json"]["messages"][-1]["content"]
        assert "<untrusted_document_data>" in user_msg
        start = user_msg.index("<untrusted_document_data>") + len("<untrusted_document_data>")
        end = user_msg.index("</untrusted_document_data>")
        seen_user_payloads.append(json.loads(user_msg[start:end].strip()))
        return _cerebras_response(
            {"content": json.dumps({"answer": "Total USD 1300.00.", "citations": []})},
            usage={"prompt_tokens": 120, "completion_tokens": 20},
        )

    monkeypatch.setattr(httpx, "post", fake_post)

    def _make_summary(n: int) -> dict:
        entries = [
            {
                "counterparty": f"Station {i}",
                "direction": "expense",
                "status": "paid",
                "category": "fuel",
                "amount": "10.00",
                "currency": "USD",
                "base_amount": "10.00",
                "base_currency": "USD",
                "issued_on": f"2026-{(i % 12) + 1:02d}-01",
                "paid_on": f"2026-{(i % 12) + 1:02d}-01",
                "reference": None,
                "description": "Fuel fill-up",
            }
            for i in range(n)
        ]
        return {
            "month": "2026-12",
            "start_date": "2026-01-01",
            "end_date": "2026-12-01",
            "range_label": "All time (Jan 2026 to Dec 2026)",
            "all_time": True,
            "currency": "USD",
            "income": "0.00",
            "expenses": f"{n * 10:.2f}",
            "open_income": "0.00",
            "open_expenses": "0.00",
            "monthly_breakdown": [
                {
                    "month": "2026-01",
                    "label": "January 2026",
                    "income": "0.00",
                    "expenses": "40.00",
                    "open_income": "0.00",
                    "open_expenses": "0.00",
                    "count": 4,
                }
            ],
            "entries": entries,
        }

    model = CerebrasProvider("csk-secret", "qwen-3.8-27b")

    # 100-entry demo ledger is never truncated (cap is 120).
    model.converse("how much money did I spend total on fuel?", summary=_make_summary(100))
    sent_100 = seen_user_payloads[-1]["summary"]
    assert sent_100["all_time"] is True
    assert sent_100["entry_count"] == 100
    assert sent_100["shown_entry_count"] == 100
    assert sent_100["entries_truncated"] is False
    assert len(sent_100["entries"]) == 100
    assert sent_100["monthly_breakdown"][0]["label"] == "January 2026"
    assert sent_100["entries"][0]["paid_on"] == "2026-01-01"
    assert sent_100["entries"][0]["base_currency"] == "USD"
    assert sent_100["entries"][0]["status"] == "paid"
    assert sent_100["entries"][0]["category"] == "fuel"

    # Larger ledgers (>120) cap shown entries at 120 and explicitly flag truncation.
    model.converse("how much money did I spend total on fuel?", summary=_make_summary(130))
    sent_130 = seen_user_payloads[-1]["summary"]
    assert sent_130["entry_count"] == 130
    assert sent_130["shown_entry_count"] == 120
    assert sent_130["entries_truncated"] is True
    assert len(sent_130["entries"]) == 120


def test_clean_currency_rejects_random_three_letter_words_and_accepts_valid_iso():
    assert fields._clean_currency("THE") is None
    assert fields._clean_currency("FOR") is None
    assert fields._clean_currency("AND") is None
    assert fields._clean_currency("TAX") is None
    assert fields._clean_currency("DEC") is None
    assert fields._clean_currency("Total for the bill in EUR") == "EUR"
    assert fields._clean_currency("USD") == "USD"
    assert fields._clean_currency("GEL") == "GEL"
    assert fields._clean_currency("₾") == "GEL"
    assert fields._clean_currency("€") == "EUR"


def test_fixture_provider_maps_subscriptions_and_supports_ui_subcategories():
    fp = FixtureProvider()
    sub_calls = fp.choose_tools("How much did I spend on subscriptions?", "2026-12", [])
    assert sub_calls[0] == ToolCall(
        "summarize_ledger", {"category": "software", "month": "2026-12", "vendor": None}
    )

    pharm_calls = fp.choose_tools("How much did I spend on pharmacy?", "2026-12", [])
    assert pharm_calls[0] == ToolCall(
        "summarize_ledger", {"category": "pharmacy", "month": "2026-12", "vendor": None}
    )

    stream_calls = fp.choose_tools("How much did I spend on streaming?", "2026-12", [])
    assert stream_calls[0] == ToolCall(
        "summarize_ledger", {"category": "streaming", "month": "2026-12", "vendor": None}
    )



def test_ollama_keeps_the_small_context_for_typical_tool_prompts(monkeypatch):
    post = Mock(return_value=_response({"message": {"content": "", "tool_calls": []}}))
    monkeypatch.setattr(httpx, "post", post)
    model = OllamaProvider("http://ollama:11434", "qwen3.5:4b")

    question = "How much did I spend on groceries and dining in November 2026?"
    model.choose_tools(question, "2026-12", [TOOL])
    assert post.call_args.kwargs["json"]["options"]["num_ctx"] == 4096

    model.choose_tools("x" * 4000, "2026-12", [TOOL])
    assert post.call_args.kwargs["json"]["options"]["num_ctx"] == 12288


def test_ollama_counts_tool_definitions_in_the_context_window(monkeypatch):
    from ledger.ask import TOOLS

    post = Mock(return_value=_response({"message": {"content": "", "tool_calls": []}}))
    monkeypatch.setattr(httpx, "post", post)
    model = OllamaProvider("http://ollama:11434", "qwen3.5:4b")

    model.choose_tools("How much did I spend on groceries?", "2026-12", TOOLS)

    assert post.call_args.kwargs["json"]["options"]["num_ctx"] == 12288


def test_ollama_gives_non_latin_receipts_the_large_context(monkeypatch):
    draft = {"direction": "expense", "amount": "12.00", "currency": "GEL"}
    post = Mock(return_value=_response({"message": {"content": json.dumps(draft)}}))
    monkeypatch.setattr(httpx, "post", post)
    model = OllamaProvider("http://ollama:11434", "qwen3.5:4b")

    model.extract("Wissol Petroleum\nTotal: 12.00 GEL")
    assert post.call_args.kwargs["json"]["options"]["num_ctx"] == 4096

    georgian = "ვისოლ პეტროლეუმი, თბილისი. საწვავი, ჯამი 12.00 ლარი. " * 25
    model.extract(georgian)
    assert post.call_args.kwargs["json"]["options"]["num_ctx"] == 12288


@pytest.mark.parametrize(
    ("provider_type", "sdk", "label"),
    [(OpenAIProvider, "openai", "OpenAI"), (AnthropicProvider, "anthropic", "Anthropic")],
)
def test_sdk_providers_share_one_error_mapping(provider_type, sdk, label):
    module = __import__(sdk)
    request = httpx.Request("POST", f"https://api.{sdk}.test/v1")
    rate_limited = module.RateLimitError(
        "slow down",
        response=httpx.Response(429, headers={"retry-after": "7"}, request=request),
        body=None,
    )
    model = provider_type("synthetic-key", "test-model")
    failing = Mock(side_effect=[rate_limited, module.APIConnectionError(request=request)])
    model._request_structured = failing
    bad_request = module.BadRequestError(
        "bad", response=httpx.Response(400, request=request), body=None
    )
    model._request_tools = Mock(side_effect=bad_request)

    with pytest.raises(providers.ProviderRateLimitError) as limited:
        model.converse("hi", is_casual=True)
    assert limited.value.retry_after == 7
    assert str(limited.value) == f"{label} rate limit reached. Try again shortly."

    with pytest.raises(ModelError, match=f"{label} could not return a structured response") as down:
        model.converse("hi", is_casual=True)
    assert down.value.transient is True

    with pytest.raises(ModelError, match=f"{label} could not select ledger tools") as bad:
        model.choose_tools("total", "2026-05", [TOOL])
    assert bad.value.transient is False


def test_a_provider_must_implement_the_whole_model_contract():
    class AnswersOnly(ModelProvider):
        def answer(self, question, passages, has_summary, **kwargs):
            return Narrative(answer="ok", citations=[])

    class StructuredOnly(LLMProvider):
        def structured(self, schema, system, text):
            raise AssertionError("not called")

    for incomplete in (AnswersOnly, StructuredOnly):
        with pytest.raises(TypeError, match="abstract"):
            incomplete()
