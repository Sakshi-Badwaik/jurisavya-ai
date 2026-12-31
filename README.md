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
- Index status and re-index controls in the library
- AI observability: model, retrieval method, chunk ids, tokens, latency, errors, fallbacks, and paid-tier-equivalent cost. Actual billed cost is shown as unknown.
- An opt-in live evaluation that compares cloud AI with the extractive baseline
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

The last run in this workspace: **44 passed**. That covers deterministic, mocked cloud, and security tests, with no network. The extractive golden set passed 31/31 on the fictional corpus.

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

## Cloud AI

Copy `.env.example` to `.env` only on your machine. Leave `AI_ENABLED=false` until you want live calls. Set `GEMINI_API_KEY`, `GEMINI_MODEL`, and `GEMINI_EMBEDDING_MODEL` together. A documented low-cost text model is `gemini-3.5-flash-lite`. A documented embedding model is `gemini-embedding-2` with `EMBEDDING_DIMENSIONS=768`. Add per-million prices (`GEMINI_INPUT_USD_PER_MILLION`, `GEMINI_OUTPUT_USD_PER_MILLION`, `GEMINI_EMBED_USD_PER_MILLION`) only after you check Google's current price card. If prices or token counts are missing, the app says cost is unknown instead of showing $0. Even when prices are set, the figure is a paid-tier-equivalent estimate, not a bill.

Existing documents are indexed on their first semantic question, or from the library with "Build index". Changing the embedding model or dimensions makes old vectors stale. "Re-index" rebuilds them atomically, so a failed rebuild keeps the previous vectors and the document.

Do not send real client documents to a cloud model.

## Repository map

`app.py` is the FastAPI entrypoint. `routes/` exposes the API. `services/` parses, retrieves, and reviews. `database/` has SQLite for local mode and a read-only sample repository for the hosted demo. `sample_documents/` holds the three fictional contracts. `evaluation/` holds the golden set, the live dataset, the held-out contracts, and saved live reports. `docs/` is the product write-up.

## Limits

No accounts, no multi-user workspaces, no contract comparison, no drafting, and no live legal research. Scanned documents are rejected because there is no OCR. The hosted demo does not remember a visitor after the tab closes.
