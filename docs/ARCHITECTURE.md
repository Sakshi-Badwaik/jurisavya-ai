# Architecture

Jurisavya AI is one FastAPI process. The browser talks to JSON routes. Those routes call services. Services read through a small repository interface so the same review code runs on SQLite or on the bundled samples.

```mermaid
flowchart LR
  browser[Browser]
  api[FastAPI]
  services[ReviewServices]
  sqlite[SQLite]
  samples[BundledContracts]
  gemini[GeminiOptional]
  browser --> api
  api --> services
  services --> sqlite
  services --> samples
  services --> gemini
```

## Frontend and backend

The UI is one Jinja page, a stylesheet, and `static/js/app.js`. It does not use React. The page loads `/api/config` and then calls the document, chat, analysis, and analytics routes. Swagger stays on `/docs`.

`app.py` exposes `app` for Uvicorn and for Vercel's FastAPI preset.

## Why there is no external database

The corpus is three short fictional contracts plus whatever the owner uploads locally. SQLite in `data/jurisavya.db` is enough, it needs no network, and it stays off Git. The hosted demo is stateless on purpose: a public portfolio should not accept uploads or keep visitor documents. Adding Postgres or Supabase would invent an operations burden this prototype does not need.

## Local and hosted modes

`VERCEL` or `APP_MODE=hosted` selects `SampleRepository`, which re-reads the three files for each request and raises on every write. Any other setting uses `SqliteRepository`. Cloud AI is forced off in hosted mode even if a key is present in the environment. The config endpoint never returns the key.

## RAG path

1. Validate the file type, size, and magic bytes.
2. Extract text with page numbers for PDF and paragraph numbers for DOCX and TXT.
3. Pack text by section, and window a section only when it passes 400 words, with a 50-word overlap.
4. For a question, score sentences by stemmed content-word overlap inside that document only.
5. Quote the matching sentences and build a citation only if the excerpt is in the chunk.
6. If a long query word never appears in the document, or the best overlap stays under half the query terms, return the abstention sentence.
7. If cloud AI is enabled, embed the chunks, rank them with NumPy cosine similarity, and ask Gemini to answer from those chunks. Bad citations and provider errors fall back to the lexical quote. The fallback is labeled.

Lexical overlap is not called semantic retrieval. Questions that look like prompt injection are answered by a guardrail before any cloud call.

## Semantic index

- **Models:** `gemini-embedding-2` at 768 dimensions for embeddings, and `gemini-3.5-flash-lite` for generation. Both are called over the v1beta REST API with the key in the `x-goog-api-key` header, never in the URL.
- **One vector per chunk:** each chunk is sent as its own request. Several parts in one Embedding 2 request would be merged into a single vector.
- **Input formats:** Embedding 2 does not accept `taskType`, so the app follows Google's prefixes. Documents use `title: {section} | text: {chunk}` and questions use `task: question answering | query: {question}`. The older `gemini-embedding-001` path still sends `taskType`.
- **Cache:** vectors are stored in the SQLite `embeddings` table, keyed by chunk, model, and dimensions. Each row also records the input format and a hash of the chunk text. A vector is reused only if all four match, so a changed model, dimension, format, or chunk text makes it stale.
- **Validation:** a returned vector must have the configured length, contain only finite values, and not be all zeros. Search runs over the selected document's chunks only.
- **Indexing:** missing vectors are filled in on the first semantic question, one chunk at a time, saving as they arrive. `POST /api/documents/{id}/index?force=true` rebuilds the whole document in memory and swaps it in one transaction, so a failure leaves the previous vectors. In hosted mode the endpoint returns 403.

## Grounded generation and contract review

- **Answers:** Gemini returns schema-constrained JSON with an answer and citations. The answer is rejected, and the extractive fallback is used with its reason shown, if any of these is true:
  - a citation is missing, or is not verbatim in a retrieved chunk
  - the answer uses verdict language
  - the answer contains a number that is not in a cited excerpt
- **Contract review:** one structured call returns a summary, fields, and risks. Every item is checked against the source.
  - Placeholder values such as "not specified" are rejected.
  - A "missing provision" claim is kept only if it is a known absence category, the keyword scan agrees, and no verified quote of that provision exists.
  - A rule absence finding is withdrawn when the model supplies a verified quote of the provision.
  - Rejected items are counted and shown.
  - If the call fails, the review falls back to rules and is labeled `rule_based_fallback`.

## Observability

`services/observability.py` collects one event per cloud call or retrieval step in a per-request context. Each event holds operation, model, status, HTTP status, attempts, latency, tokens (including thinking tokens), estimated cost, retrieval method, and chunk ids. Events are stored in the `ai_events` table and summarized on the analytics screen. They never contain the key, the question, or document text. Provider errors are reduced to their status enum. Cost is a paid-tier-equivalent estimate from `.env` prices. If any price or token count is missing, the estimate is null. Billed cost is always shown as unknown.

Schema changes are added with `ALTER TABLE` migrations on startup, so an existing `data/jurisavya.db` keeps its documents.

Chunk size stays configurable. On these short contracts, section boundaries matter more than filling a 400-word window, and the golden set is the check that the choice still finds the quoted lines.

## Failure handling

Encrypted, scanned, empty, and malformed files return an error and are not stored. There is no OCR. A cloud timeout, a 401, or a citation that is not in the source does not get replaced with a made-up answer. The UI shows the extractive result and the reason. Cost stays null when token prices or embedding usage are unknown.

## Trade-offs

SQLite and exact cosine search are simple and slow only if the library becomes large. That is acceptable for a demo. Embedding one chunk per request costs more round trips than a batch, but it is the only way to get per-chunk vectors from Embedding 2 without the async batch API. Indexing the three samples (35 chunks) used 1,409 tokens. The rule engines are transparent and brittle. They will not generalize to every draft. That brittleness is documented instead of hidden behind an untested model.
