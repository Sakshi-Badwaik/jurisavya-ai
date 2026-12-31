# Handover

## Start

```bash
cd ~/Projects/jurisavya-ai
source .venv/bin/activate
python -m uvicorn app:app --reload
```

Use http://127.0.0.1:8000. The interpreter is `.venv/bin/python` on Python 3.14.2. Dependencies for the app are already listed in `requirements.txt`. Pytest is in `requirements-dev.txt`.

## Walkthrough for a portfolio demo

1. Dashboard. With the bundled imports, document count is 3 and question count is 0 until you ask something. Latency stays "Not enough data" until then.
2. Legal Copilot. Select the mutual NDA. Ask "What is the governing law?" The quote should name Delaware and cite page 2. Ask "What is the weather on Mars?" and show the abstention.
3. Contract Intelligence. Extract clauses. Indemnification on the NDA is not found.
4. Risk Assessment. The NDA shows unlimited liability and a one-sided termination right, with the sentences attached. The screen does not say the contract is unsafe.
5. Analytics. Feedback buttons change the local counts. The evaluation panel shows the latest measured golden-set rates.
6. Delete a document you uploaded and show that a later question returns "not found". Leave the samples if you still want them on the dashboard.

## Hosted demo

Follow `docs/DEPLOYMENT.md` only after an explicit deploy approval. Public visitors cannot upload, and their chat history stays in the browser tab. Reset demo clears it.

## Cloud configuration

Create `.env` from `.env.example` locally. Set `AI_ENABLED=true`, the Gemini key, `GEMINI_MODEL`, and `GEMINI_EMBEDDING_MODEL`. Keep the same embedding model for documents and questions. If a call fails, the copilot shows the error and the extractive quote. Do not commit `.env`.

Current local state, as of 2026-12-31:
- `.env` has mode 600 and is ignored by Git. It sets `gemini-3.5-flash-lite`, `gemini-embedding-2` at 768 dimensions, and the paid-tier list prices.
- `data/jurisavya.db` has 3 documents and 35 chunks, all indexed. 
- The key reports `serviceTier: standard`. Whether billing is enabled on the Google project is not visible through the API. Check AI Studio before running large evaluations.

Cloud demo steps:
1. In the Library, the index panel shows each document as indexed, partial, or not indexed. Build or re-index from there.
2. In the Legal Copilot, ask the vendor agreement "What are the payment terms and the renewal conditions?" The answer is tagged Cloud AI. Below it are the model, the retrieved chunks with scores, tokens, and estimated cost. Billed cost says "not reported by the API".
3. In Contract Intelligence, "Extract clauses" shows the summary with citations and the count of rejected model items.
4. In Analytics, the AI observability panel lists calls, errors, fallbacks, and estimated cost. The live evaluation panel shows the last saved report. Refreshing the page never starts a run.

Live evaluation, about 55 calls and about $0.04 at paid-tier rates:

```bash
python -m evaluation.live_evaluation --live --subset full
```

## Git

The GitHub remote is `https://github.com/Sakshi-Badwaik/jurisavya-ai`. Do not push or deploy without approval. Before any commit, check `git status` for `.env`, database files, and uploaded contracts. `.gitignore` already excludes them.

## Suggested commit slices, when a commit is requested

- feat: initialize Jurisavya AI application
- feat: implement document processing
- feat: implement retrieval and citations
- feat: add contract intelligence
- feat: add risk assessment
- feat: integrate cloud AI
- test: implement evaluation suite
- docs: prepare AI PM portfolio
- chore: prepare Vercel demo deployment

## Backlog, in order

1. Run the live evaluation three times and report the variance, since one run is not a rate. Grow the held-out set to at least ten naturally worded contracts.
2. Have a person review faithfulness and risk findings on the held-out set, replacing the automated proxy.
3. Improve evidence selection for conflicting clauses. Require a citation for each side of a conflict, since this was the one live miss.
4. Add a real "task complete" control so the North Star metric is measurable.
5. Add authentication and abuse limits before any public model key.
6. Durable storage, comparison, and drafting only after those controls exist.
