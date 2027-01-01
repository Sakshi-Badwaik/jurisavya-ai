# Jurisavya AI

Legal Intelligence. Delivered with Clarity.

Jurisavya AI is a local-first portfolio prototype for evidence-backed contract review. It quotes fictional documents, marks missing terms as not found, and treats risk severity as a review priority. It is not a law firm and it does not give legal advice.

## Run it locally

```bash
cd ~/Projects/jurisavya-ai
source .venv/bin/activate
python -m uvicorn app:app --reload
```

Open http://127.0.0.1:8000

The first local start creates `data/jurisavya.db` and imports three synthetic contracts when the library is empty. Swagger is at http://127.0.0.1:8000/docs

## What works

- Dashboard counts from the local database
- Document upload for PDF, DOCX, and TXT up to 4 MB, with duplicate detection and deletion
- Extractive Q&A restricted to the selected document, with citations and abstention
- Rule-based contract fields and potential-risk findings with quoted evidence
- Feedback and usage analytics
- A 31-case golden set. The latest local run passed every case.
- Optional Gemini answers and per-chunk semantic embeddings, cached in SQLite, off unless you configure them
- A mode label on every answer: cloud AI, extractive, extractive fallback (with the reason), or guardrail
- Named provider failures, with Change provider, Test connection, and Continue in extractive mode actions. The failures are: network restricted, TLS certificate not verified, outage, key rejected, rate limit, and quota.
- Risk review that needs two operative clauses for a conflict. It lists drafting notes separately and labels standard provisions "Provision detected", "Uncertain — requires review", or "Provision not detected"
- Index status and re-index controls in the library
- AI observability: model, retrieval method, chunk ids, tokens, latency, errors, fallbacks, and paid-tier-equivalent cost. Actual billed cost is shown as unknown.
- An opt-in live evaluation that compares cloud AI with the extractive baseline
- An analytics screen that keeps these apart: offline tests, mocked provider tests, dev and held-out dataset runs, live AI results, connection failures, model-quality failures, automated faithfulness, and human review
- AI Model Studio (local only): pick Gemini or OpenRouter, use the administrator key or your own key held in browser memory, discover free models, test the connection, then activate or disconnect
- A hosted demo mode that reads the bundled contracts and refuses uploads

## Modes

| Mode | When | What it does |
| --- | --- | --- |
| Local extractive | Default | SQLite, uploads, lexical retrieval, rule-based review. No API key. |
| Local cloud AI | `AI_ENABLED=true` and a Gemini key | Adds grounded generation and cosine retrieval. Falls back to extractive answers if the call fails. |
| Hosted demo | `VERCEL` is set or `APP_MODE=hosted` | Bundled contracts only. No database writes, no uploads, no public cloud calls. Browser-session metrics. |

Lexical answers are labeled extractive. They are not described as semantic search.

## Tests

```bash
python -m pytest
```

The last run in this workspace: **143 passed**, all with no network:
- 52 offline deterministic tests, including release checks and evidence-quality tests
- 91 mocked provider tests: Gemini, OpenRouter, Studio, provider comparison, and provider failures

`python -m evaluation.release_checks` runs the suite and the golden set and saves the categorized record that the dashboard shows.

The extractive golden set passed 31/31 on the fictional corpus. No live OpenRouter request has been made by the test suite or by the assistant.

A live comparison against Gemini is opt-in and never runs on a dashboard refresh:

```bash
python -m evaluation.live_evaluation --live --subset core   # 5 cases
python -m evaluation.live_evaluation --live --subset full   # 25 questions + 5 risk cases
```

Latest full run (2026-12-31), which includes two held-out contracts:

| | Extractive | Live cloud AI |
| --- | --- | --- |
| Cases passed | 12/25 | 24/25 |
| Answer correctness | 24% | 100% |
| Citation correctness | 24% | 94% |
| Abstention | 100% | 100% |
| Risk precision / recall | 79% / 83% | 100% / 100% |

The live run made 53 calls, about 32,500 tokens, with a 2.1 s median latency. The paid-tier-equivalent estimate is $0.0375; the actual billed cost is unknown. Details and the one miss are in `docs/EVALUATION.md`.

That table predates Phase 4B. Two changes since then were measured offline only:
- **Rule wording:** the rules now accept common alternative wording for confidentiality, dispute resolution, and IP. Rule-only risk precision went from 79% to 100% (19/19), with recall still 83%. The held-out contracts informed this change.
- **Conflicting clauses:** a reported conflict must now cite both sides. Replaying the recorded answers through the new check fixes the one live miss and changes no other answer.

A Gemini and OpenRouter comparison on the five core cases ran on 2027-01-01.
- Gemini passed 5/5, with a median latency of 3.1 s.
- OpenRouter quality: **Not measured — network restricted**. This machine's network intercepts TLS to `openrouter.ai`, so every request was a connection failure, and connection failures are not scored as model errors.

Phase 5 (offline only, no live calls) added 8 synthetic contracts, split into dev and frozen held-out sets.
- Dev: 11/13, with risk precision and recall of 100%, up from 7/13 and 38%/33%.
- Held-out, measured once: 11/19 answers, with risk precision and recall of 100%, probably optimistic because the same author wrote the rules.
- Original set, extractive: answer correctness 35%, up from 24%, and risk precision and recall of 100%.
- Details are in `docs/EVALUATION.md`.

```bash
python -m evaluation.provider_comparison          # dry run: plan only, no network
python -m evaluation.provider_comparison --live   # needs both keys; free-only stays on
```

## Cloud AI

Copy `.env.example` to `.env` only on your machine. Leave `AI_ENABLED=false` until you want live calls. Set `GEMINI_API_KEY`, `GEMINI_MODEL`, and `GEMINI_EMBEDDING_MODEL` together. A documented low-cost text model is `gemini-3.5-flash-lite`. A documented embedding model is `gemini-embedding-2` with `EMBEDDING_DIMENSIONS=768`. Add per-million prices (`GEMINI_INPUT_USD_PER_MILLION`, `GEMINI_OUTPUT_USD_PER_MILLION`, `GEMINI_EMBED_USD_PER_MILLION`) only after you check Google's current price card. If prices or token counts are missing, the app says cost is unknown instead of showing $0. Even when prices are set, the figure is a paid-tier-equivalent estimate, not a bill.

Existing documents are indexed on their first semantic question, or from the library with "Build index". Changing the embedding model or dimensions makes old vectors stale. "Re-index" rebuilds them atomically, so a failed rebuild keeps the previous vectors and the document.

Do not send real client documents to a cloud model.

### OpenRouter and AI Model Studio

OpenRouter is an alternative generation provider. Gemini remains the default, and OpenRouter never embeds. With OpenRouter, evidence comes from Gemini semantic retrieval, when the administrator's Gemini embeddings are configured, or from local lexical ranking.

- **Free-only mode** is on by default (`OPENROUTER_FREE_ONLY=true`):
  - Before a call: only `openrouter/free` and models ending in `:free` are allowed, and a `:free` model that OpenRouter lists with a price is rejected. Add-on suffixes such as `:online` are rejected, and requests never include fallback model lists, plugins, or web search.
  - After a response: if OpenRouter reports a charge, or the serving model is not verified free, the answer is discarded.
- **Keys:** the administrator's `OPENROUTER_API_KEY` is used only with `AI_ENABLED=true`. A key entered in the Studio stays in that tab's memory. It is sent in an `X-AI-Key` header with each AI request, used for that request only, and never written to SQLite, logs, browser storage, or URLs.
- **Consent:** model discovery, the connection test, and Studio-routed questions send nothing until the consent box is ticked. The server also rejects Studio requests without the consent header.
- **Failures:** if generation fails, you get a labeled extractive quote, and no other provider is tried. If Gemini embeddings fail, lexical retrieval is used only if you allowed it.
- **Hosted mode:** the Studio and all of the above are off.

To try it locally, open **AI Model Studio** in the sidebar:
1. Choose OpenRouter and paste a key, or pick the administrator key.
2. Tick consent, then press **Discover free models** and **Test connection**.
3. Press **Activate**.

## Repository map

`app.py` is the FastAPI entrypoint. `routes/` exposes the API. `services/` parses, retrieves, and reviews. `database/` has SQLite for local mode and a read-only sample repository for the hosted demo. `sample_documents/` holds the three fictional contracts. `evaluation/` holds the golden set, the live dataset, the held-out contracts, and saved live reports. `docs/` is the product write-up.

## Limits

No accounts, no multi-user workspaces, no contract comparison, no drafting, and no live legal research. Scanned documents are rejected because there is no OCR. The hosted demo does not remember a visitor after the tab closes.
