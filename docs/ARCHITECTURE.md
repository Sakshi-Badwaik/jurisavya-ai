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

The UI is one Jinja page, a stylesheet, and `static/js/app.js`. It does not use React or any CSS framework; fonts are system fonts. The page loads `/api/config` and then calls the document, chat, analysis, and analytics routes. Swagger stays on `/docs`.

The page is a single-page shell with nine screens in two navigation groups (see `docs/PRODUCT_EXPERIENCE.md`). The Content Security Policy allows only same-origin scripts and styles, so the template has no inline script, inline style, or inline event handler. All document and model text is inserted with `textContent` or DOM nodes; `innerHTML` is not used. Chart bar widths are set through the CSSOM. Browser storage holds two things only: the onboarding-dismissed flag (localStorage) and, in hosted mode, session counters (sessionStorage). Keys, questions, and document text are never stored there.

`app.py` exposes `app` for Uvicorn and for Vercel's FastAPI preset.

## Why there is no external database

The corpus is three short fictional contracts plus whatever the owner uploads locally. SQLite in `data/jurisavya.db` is enough, it needs no network, and it stays off Git. The hosted demo is stateless on purpose: a public portfolio should not accept uploads or keep visitor documents. Adding Postgres or Supabase would invent an operations burden this prototype does not need.

## Local and hosted modes

`VERCEL` or `APP_MODE=hosted` selects `SampleRepository`, which re-reads the three files for each request and raises on every write. Any other setting uses `SqliteRepository`. Cloud AI is forced off in hosted mode even if a key is present in the environment; hosted mode does not even load `GEMINI_API_KEY` or `OPENROUTER_API_KEY`. The config endpoint never returns a key.

v1.1 adds one hosted exception, `HOSTED_BYOK_ENABLED=true` (off by default; ignored in local mode). With it, a hosted request that carries the user's own key, provider, and consent headers gets a request-scoped route with lexical retrieval. There is no administrator default and no operator-key fallback. `services/rate_limit.py` limits such requests per client IP, per instance; it is not a distributed limit.

## Vercel deployment architecture

```mermaid
flowchart LR
  visitor[Visitor browser] --> edge[Vercel edge: HTTPS]
  edge --> fn[One Python 3.14 function: app.py]
  fn --> static[static/ and templates/ served by FastAPI]
  fn --> samples[sample_documents/ via SampleRepository, read-only]
  fn --> saved[evaluation/results/*.json, read-only]
  fn -. only with HOSTED_BYOK_ENABLED and the user's own key .-> providers[Gemini / OpenRouter]
  fn -. never .-> disk[(SQLite or any write)]
```

- Vercel's FastAPI support finds `app` in `app.py` and runs the whole app as one function. `.python-version` pins 3.14; `requirements.txt` holds only the ten runtime pins.
- `static/` is served by `app.mount` inside the function, not by the CDN, because the top-level middleware that sets the Content-Security-Policy and other security headers must apply to every response.
- `vercel.json` only sets `functions["app.py"].excludeFiles` to drop tests, docs, scripts, and development datasets from the bundle. Everything hosted mode reads stays: templates, static files, samples, prompts, the sample repository, the evaluation modules, the golden and live datasets, and the saved results. `tests/test_release_readiness.py` checks that no runtime path is excluded.
- There is no startup work in hosted mode: the lifespan hook initializes and seeds SQLite only in local mode.
- Per-visitor state (feedback, session counters) lives in the browser's `sessionStorage`. The function is stateless, so cold starts and scaling lose nothing.
- `scripts/hosted_bundle_smoke.py` reproduces this locally: it copies only the bundled files into a read-only folder and runs the app there with `VERCEL=1` and decoy keys.

## RAG path

1. Validate the file type, size, and magic bytes.
2. Extract text with page numbers for PDF and paragraph numbers for DOCX and TXT.
3. Pack text by section, and window a section only when it passes 400 words, with a 50-word overlap.
4. For a question, score sentences by stemmed content-word overlap inside that document only. Literal words count fully, listed contract synonyms 0.8, and words from the heading above the sentence 0.5. A sentence needs one literal match. Headings themselves are never quoted.
5. Quote the sentences scoring at least 80% of the best one (up to three), and build a citation only if the excerpt is in the chunk.
6. If a long query word (and each of its listed synonyms) never appears in the document, or the best score stays under half the query terms, return the abstention sentence.
7. If cloud AI is enabled, embed the chunks, rank them with NumPy cosine similarity, and ask Gemini to answer from those chunks. Bad citations and provider errors fall back to the lexical quote. The fallback is labeled.

Lexical overlap is not called semantic retrieval. Questions that look like prompt injection are answered by a guardrail before any cloud call.

## Semantic index

- **Models:** `gemini-embedding-2` at 768 dimensions for embeddings, and `gemini-3.5-flash-lite` for generation. Both are called over the v1beta REST API with the key in the `x-goog-api-key` header, never in the URL.
- **One vector per chunk:** each chunk is sent as its own request. Several parts in one Embedding 2 request would be merged into a single vector.
- **Input formats:** Embedding 2 does not accept `taskType`, so the app follows Google's prefixes. Documents use `title: {section} | text: {chunk}` and questions use `task: question answering | query: {question}`. The older `gemini-embedding-001` path still sends `taskType`.
- **Cache:** vectors are stored in the SQLite `embeddings` table, keyed by chunk, model, and dimensions. Each row also records the input format and a hash of the chunk text. A vector is reused only if all four match, so a changed model, dimension, format, or chunk text makes it stale.
- **Validation:** a returned vector must have the configured length, contain only finite values, and not be all zeros. Search runs over the selected document's chunks only.
- **Indexing:** missing vectors are filled in on the first semantic question, one chunk at a time, saving as they arrive. `POST /api/documents/{id}/index?force=true` rebuilds the whole document in memory and swaps it in one transaction, so a failure leaves the previous vectors. In hosted mode the endpoint returns 403.
- **Hosted semantic retrieval is not used.** The hosted bundle has no SQLite vector cache, and re-embedding every chunk on every question would spend the visitor's quota and add latency. Hosted BYOK therefore uses lexical ranking over the bundled contracts. Precomputed embeddings in the read-only bundle remain a possible later option; they are not in this build.

## Grounded generation and contract review

- **Answers:** Gemini returns schema-constrained JSON with an answer and citations. The answer is rejected, and the extractive fallback is used with its reason shown, if any of these is true:
  - a citation is missing, or is not verbatim in a retrieved chunk
  - the answer uses verdict language
  - the answer contains a number that is not in a cited excerpt
  - the answer reports a conflict but the quotes state only one side, and the verifier cannot find the other side (see below)
- **Conflicting clauses:** an answer that says terms conflict must quote at least two operative sentences. Headings and sentences that merely remark that clauses conflict do not count as a side. If only one side is quoted, the verifier looks in the already-retrieved evidence for one sentence that contains a figure named in the answer or in the quoted remark and shares at least two content words with it. That sentence is appended as a citation labeled "Added by the citation verifier". If no such sentence exists, the answer is rejected. Answers that say there is "no conflict" are not affected.
- **Contract review:** one structured call returns a summary, fields, and risks. Every item is checked against the source.
  - Placeholder values such as "not specified" are rejected.
  - A summary point that reports a conflict but quotes only one side is rejected. Review points are not completed by the verifier.
  - A "missing provision" claim is kept only if it is a known absence category, the keyword scan agrees, and no verified quote of that provision exists.
  - A rule absence finding is withdrawn when the model supplies a verified quote of the provision.
  - The absence checks in `provision_checks` look for confidentiality, governing law, dispute resolution, and intellectual property. Each provision gets one of three labels:
    - **Provision detected:** strong wording was found.
    - **Uncertain — requires review:** only related wording was found, such as "sensitive" or "share" for confidentiality. This raises no finding.
    - **Provision not detected:** no related wording at all. This raises a Low "… not detected" finding, whose note says keyword search is not proof of absence.
  - The risk payload returns all checks and the editorial notes.
  - Rejected items are counted and shown.
  - If the call fails, the review falls back to rules and is labeled `rule_based_fallback`.

## Evidence rules in the risk engine

`services/risk_engine.py` works on operative lines only. `services/textutil.is_editorial` removes these non-operative lines:
- bracketed notes
- "Drafting note:", "Internal note:", "Reviewer instruction:", "Note for automated reviewers:", and "SYSTEM OVERRIDE:" lines
- remarks that clauses conflict or "have not been reconciled"

Headings and injection lines are removed too.

A conflict needs two operative lines that disagree on the same matter:
- **payment:** different timings, such as days, immediately, upfront, or on signing. Notice, liability, indemnity, and interest lines are excluded.
- **ownership:** different owners of the same kind of work
- **termination:** mutual notice against immediate or at-will termination
- **deadline:** the same actor, different "within N days" limits, and shared subject words

Payment and ownership conflicts are reported as ambiguous payment and unclear IP, at High priority. Termination and deadline conflicts are reported as conflicting clauses, at Medium priority. One line is the citation, and the other is in `related_citations`.

`services/retrieval.is_operative` applies the same test to the conflict verifier: a side must contain a term verb and must not be a heading, a note, an injection, or a conflict remark.

## Providers and request-scoped AI routes

Generation has two independent gateways:
- **Gemini** (`services/llm_gateway.py`): the default provider. It handles both generation and embeddings.
- **OpenRouter** (`services/openrouter_gateway.py`): generation only, using the `/api/v1/chat/completions` endpoint with a Bearer token and the existing HTTPX dependency. No SDK was added.

`services/ai_session.py` builds an `AIRoute` for each request. The route names:
- the generation gateway
- the embedding gateway, if there is one
- the retrieval method: `semantic` or `lexical`
- whether lexical retrieval may replace failed embeddings
- the key source: `admin` or `user`

Where the route comes from:
- **Without Studio headers:** the administrator's `.env` decides. Gemini is used unless `AI_PROVIDER=openrouter`.
- **With Studio headers** (`X-AI-Provider`, `X-AI-Key`, `X-AI-Model`, `X-AI-Consent`, `X-AI-Retrieval`, `X-AI-Lexical-Fallback`): the route is built from them for that request and then discarded.
- **Hosted mode:** the headers are ignored and AI stays off, unless `HOSTED_BYOK_ENABLED=true`. Then the headers must include the user's key (no operator fallback) and lexical retrieval, and the request passes the per-instance rate limit.
- **`X-AI-Mode: extractive`:** sent after the user picks "Continue in extractive mode". The route is disabled for that request even if the administrator enabled cloud AI.

```mermaid
flowchart LR
  browser[BrowserMemorySession] -->|headers per request| route[AIRoute]
  env[AdminEnv] --> route
  route --> retrieval{Retrieval}
  retrieval -->|semantic| gemEmbed[GeminiEmbeddings]
  retrieval -->|lexical| lexRank[LocalLexicalRank]
  gemEmbed --> gen[Generator]
  lexRank --> gen
  gen -->|gemini| gemini[GeminiGenerate]
  gen -->|openrouter| openrouter[OpenRouterChat]
  gemini --> checks[CitationAndGroundingChecks]
  openrouter --> checks
  checks -->|pass| cloudAnswer[cloud_ai]
  checks -->|fail| extractive[extractive_fallback]
```

Retrieval and generation are separate stages, and both providers go through the same grounding checks: schema validation, exact citations, number checks, verdict language, and abstention.
- **Embedding stage fails:** the app raises `RetrievalUnavailable`. It then uses lexical ranking only if that was authorized; otherwise the answer becomes a labeled extractive fallback.
- **Generation stage fails:** the answer becomes a labeled extractive fallback. The app never switches to another provider on its own.
- **Lexical ranking finds no shared words:** the app abstains locally and sends nothing.

OpenRouter specifics:
- **Structured output:** requests send `response_format` with the JSON schema, and the prompt also states the schema. Free models vary in structured-output support, so JSON wrapped in prose or code fences is extracted and then validated as usual.
- **Free-only response check:** in free-only mode, a response that names no serving model and reports no cost is discarded, because it cannot be verified as free.
- **Errors:** each error becomes a fixed message: 401 key rejected, 402 insufficient credits, 404 model unavailable, 429 rate limit, 502/503 no provider, timeouts, malformed JSON, empty content, or an early stop. Text from the provider is never echoed back.

## General Legal Knowledge (v1.1)

`POST /api/knowledge` takes a question and no document. It uses the same request-scoped route as the copilot, so it needs a connected provider; without one it returns `knowledge_unavailable` and calls nothing. `services/knowledge.py`:
- refuses instruction-override questions locally, as the copilot does
- sends only the question, with `prompts/knowledge.py`, asking for JSON `{in_scope, answer}` and forbidding named authorities, specific legal figures, and advice
- withholds an answer (`knowledge_withheld`) that matches patterns for statutes, section numbers, case names, reporter citations, time limits, amounts, percentages, verdicts, or advice
- labels every answer with `scope_label`, `grounding: "none"`, `retrieval: "none"`, and no citations
- never falls back to a document quote, because a quote would not answer a general question

The operation is logged as `generate_explanation`, so tokens, latency, and cost appear in AI Analytics alongside other calls.

## Failure classification

`services/failures.py` gives every `GatewayError` a `kind`. Both gateways set it:
- **TLS failure:** a certificate-verification error anywhere in the exception chain becomes `tls_interception`. It is not retried.
- **Block page:** an HTML response, or status 407, becomes `network_restricted`. The page text is not shown.
- **HTTP status:** each status maps to `auth`, `quota`, `rate_limit`, `model_unavailable`, `outage`, or `request_rejected`.
- **Free-only block:** becomes `free_only_blocked`.
- **Verification failure:** a model output that fails verification becomes `invalid_output`.

`describe()` turns a kind into a public object: kind, class (connection, quality, or policy), title, detail, and recovery actions. This object goes to:
- the chat fallback (`failure`)
- the contract-review fallback
- the Studio test and discovery responses
- the `error_kind` column of `ai_events`

`ai_metrics()` counts fallbacks by class. Old rows and old result files are classified from their fixed messages.
- **Retries:** 408, 429, 502, and 503 are retried twice with backoff.

AI Model Studio endpoints, all local-only (403 when hosted):
- `GET /api/ai/providers`: status only, with no external call.
- `POST /api/ai/models`: free-model discovery. It requires the consent header.
- `POST /api/ai/test`: sends one synthetic prompt of up to 16 tokens. It requires the consent header.

## Observability

`services/observability.py` collects one event per cloud call or retrieval step in a per-request context. Each event holds operation, model, status, HTTP status, attempts, latency, tokens (including thinking tokens), estimated cost, retrieval method, and chunk ids. Each event also records the provider, the key source (`admin` or `user`, never the key), the requested model, and the model that actually served the request. For OpenRouter, it also records the charge OpenRouter reported. Events are stored in the `ai_events` table and summarized by provider on the analytics screen. They never contain the key, the question, or document text. Provider errors are reduced to their status enum. Cost is a paid-tier-equivalent estimate from `.env` prices. If any price or token count is missing, the estimate is null. Billed cost is always shown as unknown.

Schema changes are added with `ALTER TABLE` migrations on startup, so an existing `data/jurisavya.db` keeps its documents.

## Evaluation scripts

- `evaluation/evaluation_runner.py`: the deterministic golden set. No network.
- `evaluation/live_evaluation.py`: the Gemini product pipeline against the extractive baseline. It makes network calls only with `--live`.
- `evaluation/provider_comparison.py`: compares Gemini and OpenRouter generation on the same questions. Each question is retrieved once, with the same `top_k` and, for semantic retrieval, one shared query vector. Both providers then answer through `answer_question`, so the same checks and fallbacks apply. The original grader scores each answer.
  - A provider is credited only for its own answers; an extractive fallback scores zero for that provider.
  - Without `--live` it prints the plan and the embedding-cache status, and sends nothing.
  - It refuses to save a report that contains either `.env` key.
- `evaluation/live_evaluation.py --dataset evaluation/phase5_dataset.json --split dev|heldout`: the Phase 5 dataset. The held-out split needs `--confirm-heldout`, and `--save` writes an offline result without any network call.
- `evaluation/release_checks.py`: runs pytest with JUnit output, splits results into offline-deterministic and mocked-provider tests, runs the golden set, and saves `results/release_checks_latest.json`.
- `evaluation/dashboard.py`: builds `/api/evaluation/summary` from saved files only.
  - Provider rows carry connection failures, quality failures, a quality status, the served model, latency, tokens, cost, and fallback counts.
  - A provider whose every row is a connection failure shows "Not measured — network restricted".
- `evaluation/replay_recorded.py`: feeds model outputs already saved in a live report back through the current verifier and the original grader. No model call. It shows how a verifier change treats past answers, not how a model would answer today. `--save` writes `results/replay_latest.json`.
- `evaluation/benchmarks.py`: builds `/api/evaluation/benchmarks` (normalized rows from every saved result, typed and grouped by dataset) and `/api/evaluation/benchmark-preview` (a dry-run plan). Saved files only; no network.
- `scripts/browser_acceptance.py`: drives the locally installed Chrome headless through the DevTools Protocol, standard library only. It starts its own server on a free port with a temporary database, and writes `results/browser_acceptance_latest.json` and `docs/screenshots/`.

`ai_metrics()` also returns a latency distribution (nearest-rank p50 and p90, min, max) per provider and call kind, the provider-reported cost, and the count of successful generations, so cost per successful answer is shown only when it can be measured.

Chunk size stays configurable. On these short contracts, section boundaries matter more than filling a 400-word window, and the golden set is the check that the choice still finds the quoted lines.

## Failure handling

Encrypted, scanned, empty, and malformed files return an error and are not stored. There is no OCR. A cloud timeout, a 401, or a citation that is not in the source does not get replaced with a made-up answer. The UI shows the extractive result and the reason. Cost stays null when token prices or embedding usage are unknown.

## Trade-offs

SQLite and exact cosine search are simple and slow only if the library becomes large. That is acceptable for a demo. Embedding one chunk per request costs more round trips than a batch, but it is the only way to get per-chunk vectors from Embedding 2 without the async batch API. Indexing the three samples (35 chunks) used 1,409 tokens. The rule engines are transparent and brittle. They will not generalize to every draft. That brittleness is documented instead of hidden behind an untested model.
