CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS users (
    id uuid PRIMARY KEY,
    email text NOT NULL UNIQUE,
    name text NOT NULL,
    password_hash text NOT NULL,
    is_guest boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now()
);

INSERT INTO users (id, email, name, password_hash, is_guest)
VALUES (
    '00000000-0000-0000-0000-000000000001',
    'demo@budgetledger.local',
    'Demo Workspace',
    '',
    true
)
ON CONFLICT (id) DO NOTHING;

CREATE TABLE IF NOT EXISTS sessions (
    token_hash text PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL
);

CREATE INDEX IF NOT EXISTS sessions_user_id ON sessions (user_id);
CREATE INDEX IF NOT EXISTS sessions_expires_at ON sessions (expires_at);

CREATE TABLE IF NOT EXISTS documents (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL DEFAULT '00000000-0000-0000-0000-000000000001'
        REFERENCES users (id) ON DELETE CASCADE,
    filename text NOT NULL,
    media_type text NOT NULL,
    sha256 text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
    draft jsonb,
    source_label text,
    source_text text
);

ALTER TABLE documents
    ADD COLUMN IF NOT EXISTS user_id uuid NOT NULL DEFAULT '00000000-0000-0000-0000-000000000001'
    REFERENCES users (id) ON DELETE CASCADE;

ALTER TABLE documents DROP CONSTRAINT IF EXISTS documents_sha256_key;
DROP INDEX IF EXISTS documents_sha256_key;
CREATE UNIQUE INDEX IF NOT EXISTS documents_user_sha256_key
    ON documents (user_id, sha256);
CREATE INDEX IF NOT EXISTS documents_user_created
    ON documents (user_id, created_at DESC, id DESC);

CREATE TABLE IF NOT EXISTS entries (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL DEFAULT '00000000-0000-0000-0000-000000000001'
        REFERENCES users (id) ON DELETE CASCADE,
    document_id uuid NOT NULL UNIQUE REFERENCES documents (id) ON DELETE CASCADE,
    direction text NOT NULL CHECK (direction IN ('income', 'expense')),
    status text NOT NULL CHECK (status IN ('paid', 'open')),
    counterparty text NOT NULL,
    reference text,
    description text NOT NULL,
    category text NOT NULL,
    amount numeric(11, 2) NOT NULL CHECK (amount > 0),
    currency text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    issued_on date NOT NULL,
    paid_on date,
    evidence text,
    CHECK ((status = 'paid') = (paid_on IS NOT NULL))
);

ALTER TABLE entries
    ADD COLUMN IF NOT EXISTS user_id uuid NOT NULL DEFAULT '00000000-0000-0000-0000-000000000001'
    REFERENCES users (id) ON DELETE CASCADE;

DROP INDEX IF EXISTS entries_invoice_key;
CREATE UNIQUE INDEX IF NOT EXISTS entries_user_invoice_key
    ON entries (user_id, direction, currency, lower(counterparty), lower(reference))
    WHERE reference IS NOT NULL;

CREATE INDEX IF NOT EXISTS entries_cash_dates ON entries (paid_on, issued_on);
CREATE INDEX IF NOT EXISTS entries_user_cash_dates ON entries (user_id, paid_on, issued_on);

CREATE TABLE IF NOT EXISTS chunks (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id uuid NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    label text NOT NULL,
    content text NOT NULL,
    embedding vector(768) NOT NULL
);

-- Databases created before chunks carried an owner get the column, a one-time backfill from
-- the owning document, and NOT NULL. The guard keeps later starts from rescanning the table.
ALTER TABLE chunks
    ADD COLUMN IF NOT EXISTS user_id uuid REFERENCES users (id) ON DELETE CASCADE;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM pg_attribute
        WHERE attrelid = 'chunks'::regclass
          AND attname = 'user_id'
          AND NOT attnotnull
    ) THEN
        UPDATE chunks c
        SET user_id = d.user_id
        FROM documents d
        WHERE d.id = c.document_id
          AND c.user_id IS NULL;
        ALTER TABLE chunks ALTER COLUMN user_id SET NOT NULL;
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS chunks_document_id ON chunks (document_id);
CREATE INDEX IF NOT EXISTS chunks_user_id ON chunks (user_id);
CREATE INDEX IF NOT EXISTS chunks_search ON chunks
    USING gin (to_tsvector('simple'::regconfig, content));
-- HNSW over cosine distance, the operator the semantic search orders by. It needs no training
-- data, unlike IVFFlat, so it stays accurate while a personal ledger grows from a few rows.
CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw ON chunks
    USING hnsw (embedding vector_cosine_ops);

CREATE TABLE IF NOT EXISTS category_budgets (
    user_id uuid NOT NULL DEFAULT '00000000-0000-0000-0000-000000000001'
        REFERENCES users (id) ON DELETE CASCADE,
    category text NOT NULL,
    monthly_limit numeric(11, 2) NOT NULL CHECK (monthly_limit > 0),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, category)
);

ALTER TABLE category_budgets
    ADD COLUMN IF NOT EXISTS user_id uuid NOT NULL DEFAULT '00000000-0000-0000-0000-000000000001'
    REFERENCES users (id) ON DELETE CASCADE;

DO $$
DECLARE
    pk_name text;
    pk_cols int;
BEGIN
    SELECT c.conname, array_length(c.conkey, 1)
    INTO pk_name, pk_cols
    FROM pg_constraint c
    JOIN pg_class t ON t.oid = c.conrelid
    JOIN pg_namespace n ON n.oid = t.relnamespace
    WHERE t.relname = 'category_budgets'
      AND n.nspname = current_schema()
      AND c.contype = 'p';

    IF pk_name IS NOT NULL AND pk_cols = 1 THEN
        EXECUTE format('ALTER TABLE category_budgets DROP CONSTRAINT %I', pk_name);
        ALTER TABLE category_budgets ADD PRIMARY KEY (user_id, category);
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS user_categories (
    user_id uuid PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
    taxonomy jsonb NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS subscriptions (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL DEFAULT '00000000-0000-0000-0000-000000000001'
        REFERENCES users (id) ON DELETE CASCADE,
    source_document_id uuid REFERENCES documents (id) ON DELETE SET NULL,
    direction text NOT NULL DEFAULT 'expense' CHECK (direction IN ('income', 'expense')),
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'paused', 'cancelled')),
    counterparty text NOT NULL,
    description text NOT NULL,
    category text NOT NULL,
    amount numeric(11, 2) NOT NULL CHECK (amount > 0),
    currency text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    cadence_unit text NOT NULL CHECK (cadence_unit IN ('day', 'week', 'month', 'year')),
    cadence_interval integer NOT NULL DEFAULT 1 CHECK (cadence_interval BETWEEN 1 AND 366),
    billing_day integer CHECK (billing_day IS NULL OR billing_day BETWEEN 1 AND 31),
    billing_month integer CHECK (billing_month IS NULL OR billing_month BETWEEN 1 AND 12),
    start_on date NOT NULL,
    next_charge_on date NOT NULL,
    last_charged_on date,
    end_on date,
    paused_at timestamptz,
    cancelled_at timestamptz,
    notes text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (end_on IS NULL OR end_on >= start_on)
);

CREATE INDEX IF NOT EXISTS subscriptions_user_status_next
    ON subscriptions (user_id, status, next_charge_on);
CREATE INDEX IF NOT EXISTS subscriptions_user_counterparty
    ON subscriptions (user_id, lower(counterparty));

ALTER TABLE entries
    ADD COLUMN IF NOT EXISTS subscription_id uuid REFERENCES subscriptions (id) ON DELETE SET NULL;
ALTER TABLE entries
    ADD COLUMN IF NOT EXISTS billing_period_date date;

CREATE UNIQUE INDEX IF NOT EXISTS entries_subscription_period_key
    ON entries (subscription_id, billing_period_date)
    WHERE subscription_id IS NOT NULL AND billing_period_date IS NOT NULL;
CREATE INDEX IF NOT EXISTS entries_user_subscription
    ON entries (user_id, subscription_id)
    WHERE subscription_id IS NOT NULL;

-- Cumulative model token usage, one row per provider and model, so token budgets and cost
-- estimates survive restarts. A provider's budget is the sum of total_tokens over its models.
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
