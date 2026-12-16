-- Brings a database created by schema.sql, before versioned migrations, to the 0001 schema.
-- The oldest such database is the v0.1.0 release, which lacks the chunk owner column, two
-- chunk indexes and token_usage. Every step is a no-op where it is already in place, and none
-- of them drops or rewrites existing data.

ALTER TABLE chunks
    ADD COLUMN IF NOT EXISTS user_id uuid REFERENCES users (id) ON DELETE CASCADE;

UPDATE chunks c
SET user_id = d.user_id
FROM documents d
WHERE d.id = c.document_id
  AND c.user_id IS NULL;

ALTER TABLE chunks ALTER COLUMN user_id SET NOT NULL;

CREATE INDEX IF NOT EXISTS chunks_user_id ON chunks (user_id);
CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw ON chunks
    USING hnsw (embedding vector_cosine_ops);

CREATE TABLE IF NOT EXISTS token_usage (
    provider text NOT NULL,
    model text NOT NULL,
    input_tokens bigint NOT NULL DEFAULT 0 CHECK (input_tokens >= 0),
    output_tokens bigint NOT NULL DEFAULT 0 CHECK (output_tokens >= 0),
    total_tokens bigint NOT NULL DEFAULT 0 CHECK (total_tokens >= 0),
    cost_usd numeric(14, 6),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (provider, model)
);
