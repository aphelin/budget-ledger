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


HYBRID_SEARCH = """
WITH inputs AS (
    SELECT websearch_to_tsquery('simple', %(keywords)s) AS keywords,
           %(vector)s::vector AS embedding,
           %(references)s::text[] AS refs
),
eligible AS (
    SELECT c.id, c.document_id, c.label, c.content, c.embedding, d.filename, d.draft
    FROM chunks c
    JOIN documents d ON d.id = c.document_id
    WHERE d.status = 'approved'
      AND d.user_id = %(user_id)s
),
lexical AS (
    SELECT c.id, row_number() OVER (
        ORDER BY ts_rank_cd(to_tsvector('simple', c.content), i.keywords) DESC, c.id
    ) AS rank
    FROM eligible c CROSS JOIN inputs i
    WHERE to_tsvector('simple', c.content) @@ i.keywords
    ORDER BY rank LIMIT %(candidates)s
),
semantic AS (
    SELECT c.id, row_number() OVER (ORDER BY c.embedding <=> i.embedding, c.id) AS rank
    FROM eligible c CROSS JOIN inputs i
    WHERE c.embedding <=> i.embedding < 1
    ORDER BY rank LIMIT %(candidates)s
),
exact AS (
    SELECT c.id, row_number() OVER (
        ORDER BY (strpos(lower(c.content), lower(c.draft ->> 'reference')) > 0) DESC, c.id
    ) AS rank
    FROM eligible c CROSS JOIN inputs i
    WHERE lower(c.draft ->> 'reference') = ANY (i.refs)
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
FROM ranks r JOIN eligible c ON c.id = r.id
GROUP BY c.id, c.document_id, c.filename, c.label, c.content
ORDER BY SUM(r.score) DESC, c.id
LIMIT %(limit)s
"""

INSERT_CHUNK = """
INSERT INTO chunks (document_id, label, content, embedding)
VALUES (%s, %s, %s, %s::vector)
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


def index_document(
    conn: Connection,
    document_id: UUID,
    pages: list[SourcePage],
    embedder: Embedder,
) -> None:
    chunks = chunks_from_pages(pages)
    if not chunks:
        return
    filename = conn.execute(
        "SELECT filename FROM documents WHERE id = %s", (document_id,)
    ).fetchone()
    title = filename["filename"] if isinstance(filename, dict) else filename[0]
    # Pass the filename as EmbeddingGemma's title for each chunk.
    title = title.replace("|", " ")[:120]
    for start in range(0, len(chunks), 16):
        batch = chunks[start : start + 16]
        vectors = embedder.embed([f"title: {title} | text: {content}" for _, content in batch])
        if len(vectors) != len(batch):
            raise ModelError("The embedding service returned the wrong batch size.")
        with conn.cursor() as cursor:
            cursor.executemany(
                INSERT_CHUNK,
                [
                    (document_id, label, content, vector_literal(vector))
                    for (label, content), vector in zip(batch, vectors, strict=True)
                ],
            )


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
        cursor.execute(HYBRID_SEARCH, params)
        return cursor.fetchall()
