"""Chunking and single-database lexical, vector and exact-reference retrieval."""

import math
import re
from typing import TypedDict
from uuid import UUID

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from ledger.auth import DEMO_USER_ID
from ledger.providers import VECTOR_DIMENSIONS, Embedder, ModelError
from ledger.schemas import SourcePage

CHUNK_CHARS = 1100
OVERLAP_CHARS = 120
CANDIDATE_LIMIT = 24
RESULT_LIMIT = 5
EMBED_BATCH_SIZE = 16
STOP_WORDS = frozenset(
    "a an and are as at be by can could did do does for from get give had has have how i in is it "
    "me my of on or please show tell than that the their this to us was were what when where which "
    "who will with would you your".split()
)


class Hit(TypedDict):
    document_id: str
    filename: str
    label: str
    excerpt: str


# The approved-chunk scope is inlined into every branch (NOT MATERIALIZED) and the query
# parameters are used directly, so the lexical branch can use the chunks_search GIN index and
# the nearest-neighbour branch the chunks_embedding_hnsw index.
HYBRID_SEARCH = """
WITH approved AS NOT MATERIALIZED (
    SELECT c.id, c.document_id, c.label, c.content, c.embedding, d.filename, d.draft
    FROM chunks c
    JOIN documents d ON d.id = c.document_id
    WHERE c.user_id = %(user_id)s
      AND d.user_id = %(user_id)s
      AND d.status = 'approved'
),
lexical AS (
    SELECT c.id, row_number() OVER (
        ORDER BY ts_rank_cd(
            to_tsvector('simple', c.content), websearch_to_tsquery('simple', %(keywords)s)
        ) DESC, c.id
    ) AS rank
    FROM approved c
    WHERE to_tsvector('simple', c.content) @@ websearch_to_tsquery('simple', %(keywords)s)
    ORDER BY rank LIMIT %(candidates)s
),
nearest AS (
    SELECT c.id, c.embedding <=> %(vector)s::vector AS distance
    FROM approved c
    ORDER BY c.embedding <=> %(vector)s::vector
    LIMIT %(candidates)s
),
semantic AS (
    SELECT id, row_number() OVER (ORDER BY distance, id) AS rank
    FROM nearest
    WHERE distance < 1
),
exact AS (
    SELECT c.id, row_number() OVER (
        ORDER BY (strpos(lower(c.content), lower(c.draft ->> 'reference')) > 0) DESC, c.id
    ) AS rank
    FROM approved c
    WHERE lower(c.draft ->> 'reference') = ANY (%(references)s::text[])
    ORDER BY rank LIMIT %(candidates)s
),
ranks AS (
    SELECT id, 1.0 / (60 + rank) AS score FROM lexical
    UNION ALL
    SELECT id, 1.0 / (60 + rank) FROM semantic
    UNION ALL
    SELECT id, 1.0 + 1.0 / (60 + rank) FROM exact
)
SELECT c.document_id::text, c.filename, c.label, c.content AS excerpt
FROM ranks r JOIN approved c ON c.id = r.id
GROUP BY c.id, c.document_id, c.filename, c.label, c.content
ORDER BY SUM(r.score) DESC, c.id
LIMIT %(limit)s
"""

# HNSW post-filters its candidates, so without iterative scans a user who owns few of the
# chunks could get fewer than CANDIDATE_LIMIT neighbours back. pgvector added the setting in
# 0.8; older versions reject it once the extension is loaded, which would fail every search.
ITERATIVE_VECTOR_SCAN = "SET LOCAL hnsw.iterative_scan = relaxed_order"
_ITERATIVE_SCAN_MIN_VERSION = (0, 8)
_iterative_scan = False

# Chunks take their owner from the document row, so chunks.user_id always matches it.
INSERT_CHUNK = """
INSERT INTO chunks (document_id, user_id, label, content, embedding)
SELECT v.document_id, d.user_id, v.label, v.content, v.embedding
FROM (VALUES (%s::uuid, %s::text, %s::text, %s::vector))
    AS v (document_id, label, content, embedding)
JOIN documents d ON d.id = v.document_id
"""


def chunks_from_pages(pages: list[SourcePage]) -> list[tuple[str, str]]:
    chunks = []
    for page in pages:
        content = re.sub(r"\s+", " ", page.text.replace("\x00", " ")).strip()
        position = 0
        while position < len(content):
            end = min(len(content), position + CHUNK_CHARS)
            if end < len(content):
                boundary = content.rfind(" ", position + CHUNK_CHARS // 2, end)
                if boundary > position:
                    end = boundary
            chunks.append((page.label, content[position:end].strip()))
            if end == len(content):
                break
            position = end - OVERLAP_CHARS
            next_space = content.find(" ", position, end)
            if next_space > position:
                position = next_space + 1
    return chunks


def vector_literal(vector: list[float]) -> str:
    if (
        len(vector) != VECTOR_DIMENSIONS
        or not all(math.isfinite(value) for value in vector)
        or not any(vector)
    ):
        raise ModelError("Embedding vector failed the search index shape check.")
    return "[" + ",".join(map(str, vector)) + "]"


def configure_vector_scan(conn: Connection) -> None:
    """Enable iterative HNSW scans when the installed pgvector supports them."""
    global _iterative_scan
    row = conn.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'").fetchone()
    version = row["extversion"] if row else ""
    parts = tuple(int(part) for part in re.findall(r"\d+", str(version))[:2])
    _iterative_scan = parts >= _ITERATIVE_SCAN_MIN_VERSION


# A chunk ready to insert: page label, text, and its embedding as a vector literal.
ChunkRow = tuple[str, str, str]


def embed_chunks(pages: list[SourcePage], title: str, embedder: Embedder) -> list[ChunkRow]:
    """Chunk ``pages`` and embed each chunk, with ``title`` as EmbeddingGemma's title.

    This calls the embedding model, so run it before opening the transaction that stores the
    rows with ``insert_chunks``.
    """
    chunks = chunks_from_pages(pages)
    clean_title = title.replace("|", " ")[:120]
    rows: list[ChunkRow] = []
    for start in range(0, len(chunks), EMBED_BATCH_SIZE):
        batch = chunks[start : start + EMBED_BATCH_SIZE]
        vectors = embedder.embed(
            [f"title: {clean_title} | text: {content}" for _, content in batch]
        )
        if len(vectors) != len(batch):
            raise ModelError("The embedding service returned the wrong batch size.")
        rows.extend(
            (label, content, vector_literal(vector))
            for (label, content), vector in zip(batch, vectors, strict=True)
        )
    return rows


def insert_chunks(conn: Connection, document_id: UUID, rows: list[ChunkRow]) -> None:
    """Store embedded chunks for ``document_id``; they inherit the document's owner."""
    if not rows:
        return
    with conn.cursor() as cursor:
        cursor.executemany(
            INSERT_CHUNK, [(document_id, label, content, vector) for label, content, vector in rows]
        )


def replace_chunks(
    conn: Connection, document_id: UUID, rows: list[ChunkRow], *, user_id: UUID
) -> None:
    """Swap the stored chunks of ``document_id`` for ``rows``."""
    conn.execute(
        "DELETE FROM chunks WHERE document_id = %s AND user_id = %s", (document_id, user_id)
    )
    insert_chunks(conn, document_id, rows)


def index_document(
    conn: Connection,
    document_id: UUID,
    pages: list[SourcePage],
    embedder: Embedder,
    *,
    user_id: UUID | None = None,
) -> None:
    """Embed and store the chunks of ``document_id``; chunks inherit the document's owner.

    Pass ``user_id`` to restrict the document lookup to that user.
    """
    if not chunks_from_pages(pages):
        return
    if user_id is None:
        document = conn.execute(
            "SELECT filename FROM documents WHERE id = %s", (document_id,)
        ).fetchone()
    else:
        document = conn.execute(
            "SELECT filename FROM documents WHERE id = %s AND user_id = %s",
            (document_id, user_id),
        ).fetchone()
    if document is None:
        raise ValueError("Document not found.")
    title = document["filename"]
    insert_chunks(conn, document_id, embed_chunks(pages, title, embedder))


def keywords_from_query(query: str) -> str:
    words = dict.fromkeys(re.findall(r"[^\W_]+", query.lower()))
    kept = [word for word in words if word not in STOP_WORDS]
    return " OR ".join((kept or list(words))[:24])


_MONTH_SHORTHAND = (
    "jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    "jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
)
_NON_REFERENCE_TOKEN_RE = re.compile(
    rf"^(?:"
    rf"q[1-4](?:[-_/]?(?:19|20)\d{{2}})?"
    rf"|(?:19|20)\d{{2}}[-_/]?q[1-4]"
    rf"|(?:0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?(?:{_MONTH_SHORTHAND})"
    rf"|(?:{_MONTH_SHORTHAND})(?:0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?"
    rf")$",
    re.IGNORECASE,
)


def references_from_query(query: str) -> list[str]:
    # Normalize consecutive whitespace first to prevent regex backtracking on adversarial inputs.
    normalized = re.sub(r"\s+", " ", query)
    # Identifier-shaped tokens and bare numbers explicitly identified as an invoice/reference.
    references = re.findall(
        r"(?i)(?<!\w)(?=[A-Za-z0-9./_-]*\d)[A-Za-z0-9]+(?:[-_./][A-Za-z0-9]+)+(?!\w)",
        normalized,
    )
    references += re.findall(
        r"(?i)\b(?:invoice|reference)(?:\s+(?:no\.?|number))?(?:\s*[:#]\s*|\s+)(\d{2,})\b",
        normalized,
    )
    references += re.findall(r"(?i)\b(?=[a-z0-9]*[a-z])(?=[a-z0-9]*\d)[a-z0-9]{2,40}\b", normalized)
    short_query = normalized.strip().strip("#")
    if re.fullmatch(r"[A-Za-z0-9./_-]{2,40}", short_query) and any(
        char.isdigit() for char in short_query
    ):
        references.append(short_query)
    return list(
        dict.fromkeys(
            value.lower()
            for value in references
            if len(value) <= 100 and not _NON_REFERENCE_TOKEN_RE.fullmatch(value)
        )
    )[:10]


def search_documents(
    pool: ConnectionPool,
    query: str,
    embedder: Embedder,
    *,
    user_id: UUID = DEMO_USER_ID,
) -> list[Hit]:
    vectors = embedder.embed([f"task: search result | query: {query}"])
    if len(vectors) != 1:
        raise ModelError("The embedding service returned the wrong query vector count.")
    params = {
        "keywords": keywords_from_query(query),
        "references": references_from_query(query),
        "vector": vector_literal(vectors[0]),
        "candidates": CANDIDATE_LIMIT,
        "limit": RESULT_LIMIT,
        "user_id": user_id,
    }
    with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cursor:
        if _iterative_scan:
            cursor.execute(ITERATIVE_VECTOR_SCAN)
        cursor.execute(HYBRID_SEARCH, params)
        return cursor.fetchall()
