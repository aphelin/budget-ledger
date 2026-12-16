import inspect
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from ledger.auth import DEMO_USER_ID
from ledger.providers import VECTOR_DIMENSIONS, FixtureEmbedder, ModelError
from ledger.schemas import SourcePage
from ledger.search import (
    CHUNK_CHARS,
    HYBRID_SEARCH,
    chunks_from_pages,
    index_document,
    keywords_from_query,
    references_from_query,
    search_documents,
    vector_literal,
)


def test_chunking_keeps_page_labels_and_uses_small_overlapping_chunks():
    text = " ".join(f"invoice-line-{i}" for i in range(300))
    chunks = chunks_from_pages(
        [
            SourcePage(label="Page 1", text=text),
            SourcePage(label="Page 2", text="Important\n receipt"),
        ]
    )
    assert len(chunks) > 3
    assert chunks[0][1].split()[0] == "invoice-line-0"
    assert "invoice-line-299" in chunks[-2][1]
    assert set(chunks[0][1].split()) & set(chunks[1][1].split())
    assert all(len(content) <= CHUNK_CHARS for _, content in chunks)
    assert chunks[-1] == ("Page 2", "Important receipt")


def test_search_tokens_keep_keywords_and_invoice_references():
    assert (
        keywords_from_query("What was the Bluebird invoice charge?")
        == "bluebird OR invoice OR charge"
    )
    assert references_from_query("Who invoiced INV-1042 or reference #5001?") == [
        "inv-1042",
        "5001",
    ]
    assert references_from_query("Find invoice INV1042.") == ["inv1042"]
    assert references_from_query("A café") == []
    assert references_from_query("R-123/4") == ["r-123/4"]


def test_references_from_query_ignores_quarters_and_shorthand_dates():
    assert references_from_query("What did I spend in Q1 and Q4?") == []
    assert references_from_query("Compare q2 vs Q3 expenses in Q1-2026") == []
    assert references_from_query("Paid 400GEL at Wissoli on 6dec") == ["400gel"]
    assert references_from_query("Check dec6 and 15may receipts") == []
    assert references_from_query("6dec") == []
    assert references_from_query("dec6") == []
    assert references_from_query("Q4") == []
    assert references_from_query("Find INV-1042 from Q2 on dec6") == ["inv-1042"]


def test_invalid_embedding_is_rejected_before_sql():
    for bad in ([0.0] * VECTOR_DIMENSIONS, [float("inf")] * VECTOR_DIMENSIONS, [1.0]):
        with pytest.raises(ModelError, match="shape"):
            vector_literal(bad)


@pytest.mark.parametrize("function", [index_document, search_documents])
def test_indexing_and_search_require_the_owner(function):
    user_id = inspect.signature(function).parameters["user_id"]
    assert user_id.kind is inspect.Parameter.KEYWORD_ONLY
    assert user_id.default is inspect.Parameter.empty


def test_index_and_search_use_matching_embeddinggemma_prompt_styles():
    embedder = Mock(wraps=FixtureEmbedder())
    doc = uuid4()
    writer = Mock()
    conn = SimpleNamespace(
        execute=Mock(return_value=SimpleNamespace(fetchone=lambda: {"filename": "INV-1042.pdf"})),
        cursor=lambda: nullcontext(writer),
    )
    index_document(
        conn,
        doc,
        [SourcePage(label="Page 1", text="Software subscription")],
        embedder,
        user_id=DEMO_USER_ID,
    )
    assert conn.execute.call_args.args[1] == (doc, DEMO_USER_ID)
    assert embedder.embed.call_args.args[0] == ["title: INV-1042.pdf | text: Software subscription"]
    rows = writer.executemany.call_args.args[1]
    assert rows[0][:3] == (doc, "Page 1", "Software subscription")

    reader = Mock()
    reader.fetchall.return_value = [
        {
            "document_id": str(doc),
            "filename": "INV-1042.pdf",
            "label": "Page 1",
            "excerpt": "Software subscription",
        }
    ]
    readonly = SimpleNamespace(cursor=lambda **_: nullcontext(reader))
    pool = SimpleNamespace(connection=lambda: nullcontext(readonly))
    hits = search_documents(pool, "what was INV-1042?", embedder, user_id=DEMO_USER_ID)
    assert hits == reader.fetchall.return_value
    assert embedder.embed.call_args.args[0] == ["task: search result | query: what was INV-1042?"]
    sql, params = reader.execute.call_args.args
    assert sql == HYBRID_SEARCH
    assert params["references"] == ["inv-1042"]
    assert params["limit"] == 5
    assert params["user_id"] == DEMO_USER_ID
