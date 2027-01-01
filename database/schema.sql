PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    filename TEXT NOT NULL,
    file_ext TEXT NOT NULL,
    content_hash TEXT NOT NULL UNIQUE,
    byte_size INTEGER NOT NULL,
    status TEXT NOT NULL,
    preview TEXT,
    full_text TEXT,
    page_count INTEGER,
    synthetic INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT 'upload',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS document_chunks (
    id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    page_number INTEGER,
    paragraph_number INTEGER,
    section_label TEXT,
    chunk_index INTEGER NOT NULL,
    text TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    word_count INTEGER NOT NULL,
    locator_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_chunks_document ON document_chunks(document_id);

CREATE TABLE IF NOT EXISTS embeddings (
    id TEXT PRIMARY KEY,
    chunk_id TEXT NOT NULL REFERENCES document_chunks(id) ON DELETE CASCADE,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    model TEXT NOT NULL,
    dimensions INTEGER NOT NULL,
    vector_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    input_format TEXT NOT NULL DEFAULT 'legacy',
    content_hash TEXT,
    UNIQUE (chunk_id, model, dimensions)
);

CREATE INDEX IF NOT EXISTS idx_embeddings_document ON embeddings(document_id);

CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    document_id TEXT REFERENCES documents(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    retrieval TEXT,
    citations_json TEXT,
    abstained INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    mode_label TEXT
);

CREATE INDEX IF NOT EXISTS idx_messages_conversation ON messages(conversation_id);

CREATE TABLE IF NOT EXISTS contract_analyses (
    id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    payload_json TEXT NOT NULL,
    mode TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_analyses_document ON contract_analyses(document_id);

CREATE TABLE IF NOT EXISTS risk_findings (
    id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    category TEXT NOT NULL,
    title TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('High', 'Medium', 'Low')),
    evidence TEXT NOT NULL,
    evidence_type TEXT NOT NULL,
    citation_json TEXT NOT NULL,
    explanation TEXT NOT NULL,
    review_question TEXT NOT NULL,
    review_status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'rule',
    ai_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_risks_document ON risk_findings(document_id);
CREATE INDEX IF NOT EXISTS idx_risks_severity ON risk_findings(severity);

CREATE TABLE IF NOT EXISTS feedback (
    id TEXT PRIMARY KEY,
    message_id TEXT,
    document_id TEXT REFERENCES documents(id) ON DELETE SET NULL,
    rating TEXT NOT NULL CHECK (rating IN ('positive', 'negative')),
    comment TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS query_events (
    id TEXT PRIMARY KEY,
    document_id TEXT REFERENCES documents(id) ON DELETE SET NULL,
    question TEXT,
    outcome TEXT NOT NULL,
    retrieval_mode TEXT,
    latency_ms INTEGER,
    retrieval_hit INTEGER,
    cloud_used INTEGER NOT NULL DEFAULT 0,
    input_tokens INTEGER,
    output_tokens INTEGER,
    estimated_cost_usd REAL,
    created_at TEXT NOT NULL,
    answer_mode TEXT
);

CREATE INDEX IF NOT EXISTS idx_events_created ON query_events(created_at);

-- Metadata only. No prompts, questions, document text, or credentials.
CREATE TABLE IF NOT EXISTS ai_events (
    id TEXT PRIMARY KEY,
    request_id TEXT,
    source TEXT NOT NULL,
    document_id TEXT,
    operation TEXT NOT NULL,
    model TEXT,
    status TEXT NOT NULL,
    http_status INTEGER,
    attempts INTEGER,
    latency_ms INTEGER,
    input_tokens INTEGER,
    output_tokens INTEGER,
    thought_tokens INTEGER,
    estimated_cost_usd REAL,
    retrieval_method TEXT,
    chunk_ids_json TEXT,
    error TEXT,
    created_at TEXT NOT NULL,
    provider TEXT,
    key_source TEXT,
    requested_model TEXT,
    provider_cost_usd REAL,
    error_kind TEXT
);

CREATE INDEX IF NOT EXISTS idx_ai_events_created ON ai_events(created_at);

CREATE TABLE IF NOT EXISTS evaluation_runs (
    id TEXT PRIMARY KEY,
    mode TEXT NOT NULL,
    results_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
