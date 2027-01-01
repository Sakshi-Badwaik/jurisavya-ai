# Handover

## Start

```bash
cd jurisavya-ai
source .venv/bin/activate
python -m uvicorn app:app --reload
```

Use http://127.0.0.1:8000. The interpreter is `.venv/bin/python` on Python 3.14.2. Dependencies for the app are already listed in `requirements.txt`. Pytest is in `requirements-dev.txt`.

## Walkthrough for a portfolio demo

1. Overview. With the bundled imports, document count is 3 and question count is 0 until you ask something. Median answer time reads "No data yet". Press **Start the sample walkthrough** for a guided tour that needs no key.
2. Legal Copilot. Select the mutual NDA. Ask "What is the governing law?" The quote should name Delaware and cite page 2; expand the citation card. Ask "What is the weather on Mars?" and show "Insufficient evidence".
3. Contract Intelligence. Press **Review contract**. Each provision shows "Provision detected", "Uncertain — requires review", or "Provision not detected"; select one to see its excerpt on the right. Indemnification on the NDA is not detected.
4. Risk Intelligence. The NDA shows unlimited liability and a one-sided termination right, with the sentences attached. Filter by severity. The screen does not say the contract is unsafe.
5. Model Benchmarking. Saved results grouped by dataset; OpenRouter reads "Not measured — network restricted". Preview a run to show the plan and approval note.
6. AI Analytics. Feedback buttons change the local counts; cost is split into estimated, reported, and billed (unknown).
7. Document Library. Drag a synthetic TXT in, drop it again to show duplicate detection, then delete it (with confirmation) and show that a later question returns "Insufficient evidence".

## Hosted demo

Follow `docs/DEPLOYMENT.md` only after an explicit deploy approval. Public visitors cannot upload, and their chat history stays in the browser tab. Reset demo clears it.

## Cloud configuration

Create `.env` from `.env.example` locally. Set `AI_ENABLED=true`, the Gemini key, `GEMINI_MODEL`, and `GEMINI_EMBEDDING_MODEL`. Keep the same embedding model for documents and questions. If a call fails, the copilot shows the error and the extractive quote. Do not commit `.env`.

Local setup notes:
- `.env` is ignored by Git. With `AI_ENABLED=false` the administrator's cloud AI is off and the index panel shows "Cloud AI off". OpenRouter settings are `OPENROUTER_MODEL=openrouter/free` and `OPENROUTER_FREE_ONLY=true`.
- To reproduce the Phase 3 Gemini setup, set:
  - `AI_ENABLED=true`
  - `GEMINI_MODEL=gemini-3.5-flash-lite`
  - `GEMINI_EMBEDDING_MODEL=gemini-embedding-2`
  - `EMBEDDING_DIMENSIONS=768`
  - optionally, the three `GEMINI_*_USD_PER_MILLION` prices
- Stored `gemini-embedding-2` vectors in `data/jurisavya.db` (768 dimensions for the three samples, 35 chunks) are reused as soon as the embedding model setting matches again. The `ai_events` table gained `provider`, `key_source`, `requested_model`, and `provider_cost_usd` columns through an in-place migration.
- The Gemini key reported `serviceTier: standard` in Phase 3. Whether billing is enabled on the Google project is not visible through the API. Check AI Studio before running large evaluations.

## AI Model Studio and OpenRouter (Phase 4A)

- **OpenRouter:** generation only. Gemini stays the default provider.
- **Keys:**
  - A user's key lives in browser memory for one tab and travels in request headers. It is never stored.
  - The administrator's OpenRouter key counts only with `AI_ENABLED=true`.
- **Free-only mode:** the default. It allows only `openrouter/free` and verified `:free` models, and discards any response that OpenRouter reports as charged.
- **No live OpenRouter request has been made yet.** All OpenRouter behavior is covered by mocked tests in `tests/test_openrouter.py`.

Testing OpenRouter by hand (this is the only step that contacts OpenRouter):
1. Start the app and open **AI Model Studio** in the sidebar.
2. Set **Provider** to OpenRouter.
3. Choose **Use my own key for this tab** and paste the key. **Use the administrator key** works only when `AI_ENABLED=true`.
4. Set **Retrieval** to "Local lexical retrieval". Gemini semantic retrieval needs the administrator's Gemini embeddings configured.
5. Tick the consent box.
6. Press **Discover free models**. The model list fills with `openrouter/free` and zero-priced `:free` models.
7. Leave `openrouter/free` selected and press **Test connection**. One synthetic prompt is sent, with no document text. The result shows the requested model, the model that served it, the tokens, and the reported cost, which should be $0.
8. Press **Activate**. The top pill now shows the Studio session.
9. In **Legal Copilot**, select the NDA and ask "What is the governing law?" The answer should be tagged Cloud AI, show OpenRouter, the requested and serving models, and lexical retrieval, and cite the Delaware clause. If the free model returns unusable output, the answer is tagged "extractive fallback" with the reason.
10. In **Analytics**, the observability table lists the OpenRouter calls by provider.
11. Press **Disconnect** in the Studio to forget the key.

## Phase 4B release checkpoint (2027-01-01)

Everything below was checked offline, except the approved provider comparison.
- **Operating modes:** mocked tests in `tests/test_release_checks.py` cover four modes and check which services each one calls:
  - Gemini generation with Gemini embeddings
  - OpenRouter generation with Gemini embeddings
  - OpenRouter generation with lexical retrieval
  - extractive mode with no cloud call
- **Index reuse:**
  - A test copies `data/jurisavya.db` and confirms all stored vectors are reused with zero embedding calls.
  - The evaluation cache `data/live_eval.db` holds all 52 chunks of the five evaluation contracts.
- **Quality fixes:** absence wording, and two-sided citations for conflicts. Numbers and caveats are in `docs/EVALUATION.md`.
- **Security review:** no finding at medium severity or above. One low finding was fixed: free-only mode now discards an unverifiable OpenRouter response.
  - A scan found neither real key in any file outside `.env` or in Git history.
  - Fake test keys no longer use real key prefixes.
- **Provider comparison:** run with approval on 2027-01-01.
  - Gemini passed 5/5 on its own answers, with a median latency of 3,078 ms.
  - OpenRouter was blocked by this machine's network. TLS interception returns "Access Denied" for `openrouter.ai`, so all five requests fell back and no OpenRouter quality was measured.
  - The manual Studio test will hit the same block on this network.
  - Rerun it from a network that allows `openrouter.ai`. Do not disable certificate checks.
- **Pending:** a rerun of `live_evaluation --subset full` to measure the revised conflict prompt. This needs approval.
- **Model defaults:** with the current `.env`, the script uses `gemini-3.5-flash-lite` and `gemini-embedding-2` at 768 dimensions when the Gemini model settings are blank. You can override them with `--gemini-model` and `--openrouter-model`.

## Phase 5 release checkpoint (2027-01-01)

Phase 5 made no live API call.
- **Provider failures:**
  - `services/failures.py` names each failure and classifies it as connection, quality, or policy.
  - The chat, contract-review, and Studio test and discovery responses carry a `failure` object. The UI renders it with **Change provider**, **Test connection**, and **Continue in extractive mode** buttons.
  - "Continue in extractive mode" sends `X-AI-Mode: extractive`, and the Studio shows **Allow cloud AI again**.
  - TLS failures are not retried. Certificate checks stay on.
  - `ai_events.error_kind` is stored, and the analytics screen splits fallbacks by class.
- **Evidence quality:** conflicts need two operative clauses. Notes, reviewer instructions, and "these conflict" remarks are listed as editorial and never used as evidence. Provision checks use three labels: detected, uncertain, and not detected.
- **Dataset:** `evaluation/phase5_dataset.json` adds 8 synthetic contracts:
  - 3 dev contracts, which may be tuned against
  - 5 held-out contracts, frozen in `evaluation/heldout_v2/FROZEN.sha256` and measured once
  - Do not edit the held-out files or labels. Add a new held-out set for the next release.
- **Dashboard:** Analytics reads `/api/evaluation/summary`, which uses saved files only. It shows, each separately:
  - offline tests and mocked provider tests
  - dev, held-out, and original dataset runs
  - the Phase 3 live run and the Phase 4 comparison
  - automated faithfulness and human review

  OpenRouter shows "Not measured — network restricted".
- **Before a commit:** run `python -m evaluation.release_checks`. It refreshes the test record the dashboard shows.
- **Results:** 143 tests passed (52 offline, 91 mocked), and the golden set passed 31/31.
  - Dev split: 11/13, with risk precision and recall of 100%.
  - Held-out split: 11/19, with risk precision and recall of 100%, probably optimistic.
  - Original extractive set: 14/25, with risk precision and recall of 100%.
  - Replay: 17/17.
  - Details are in `docs/EVALUATION.md`.

## Phase 5B and 6 release checkpoint (2027-01-01)

No live API call was made. OpenRouter was not retried.
- **UI:** new design system, two navigation groups, mobile menu, onboarding and sample walkthrough, and redesigned Copilot, Library, Contract Intelligence, Risk Intelligence, AI Analytics, Model Benchmarking, AI Model Studio, and Responsible AI screens. See `docs/PRODUCT_EXPERIENCE.md`.
- **Benchmarking:** `evaluation/benchmarks.py` and two read-only routes. The runner preview cannot start a run. `provider_comparison` gained `--dataset`, `--split`, `--subset`, and `--confirm-heldout`.
- **Retrieval:** contract synonyms, no quoted headings, tighter sentence selection. Dev only. The held-out split was not rerun and is no longer a clean estimate.
- **Browser acceptance:** `python scripts/browser_acceptance.py` (local Chrome, no install). It found and fixed: a double-delete race in the confirmation dialog, a 182 px mobile overflow from screen-reader-only table text, and four badge colors below WCAG AA contrast.
- **Results:** 172 tests passed (81 offline, 91 mocked); golden 31/31; dev 13/13; original extractive set 14/25; replay 17/17; browser 85/85.
- **Before a commit:** `python -m evaluation.release_checks`, `python scripts/browser_acceptance.py`, then `docs/RELEASE_CHECKLIST.md`.

## Phase 7 and 8 portfolio release candidate (2027-01-01)

No live API call was made, OpenRouter was not retried, and the held-out split was not rerun. Nothing was pushed or deployed.
- **Vercel readiness:** `vercel.json` trims development files from the function bundle (84 of 139 files kept, about 1.2 MB before dependencies). Every compiled dependency has a manylinux wheel for Python 3.14. `tests/test_release_readiness.py` covers the manifest, entrypoint, pins, and hosted lockdown.
- **Hosted labeling:** a portfolio banner and an accurate index panel say hosted answers are extractive, not live LLM output.
- **New checks:** `scripts/hosted_bundle_smoke.py` runs hosted mode from a read-only copy of the bundle with decoy keys; browser acceptance gained hosted banner and header-override checks.
- **Docs:** recruiter README, [PORTFOLIO_CASE_STUDY.md](PORTFOLIO_CASE_STUDY.md), [DEMO_SCRIPT.md](DEMO_SCRIPT.md), a full [DEPLOYMENT.md](DEPLOYMENT.md) runbook, and refreshed PRD, business case, roadmap, decisions, architecture, responsible AI, and evaluation.
- **Results:** 186 tests passed (95 offline, 91 mocked); golden 31/31; dev 13/13; original extractive set 14/25; replay 17/17; hosted bundle smoke 27/27; browser 89/89.
- **Next owner steps:** push `main` and the `v1.0.0-rc.1` tag, then follow `docs/DEPLOYMENT.md`. Add the live URL to the README after the post-deployment checks pass.

## v1.0.0 production release (2027-01-01)

`main` and `v1.0.0-rc.1` were pushed, and Vercel deployed `ed36048` to [https://jurisavya-ai.vercel.app](https://jurisavya-ai.vercel.app/). Read-only post-deployment checks passed and matched a local hosted run; results are in `docs/RELEASE_CHECKLIST.md`. No live AI call was made and no code changed. The docs now carry the live URL, and the runbook's write-refusal checks use a made-up document ID so they cannot touch a real sample.
- **Owner steps:** confirm in the Vercel dashboard that only `APP_MODE` and `AI_ENABLED` are set and that no storage or integrations exist, then push the release commit and the `v1.0.0` tag.

## Gemini cloud demo

These steps need the restored Gemini settings listed under Cloud configuration.
1. In the Library, the index panel shows each document as indexed, partial, or not indexed. Build or re-index from there.
2. In the Legal Copilot, ask the vendor agreement "What are the payment terms and the renewal conditions?" The answer is tagged Cloud AI. Below it are the model, the retrieved chunks with scores, tokens, and estimated cost. Billed cost says "not reported by the API".
3. In Contract Intelligence, "Extract clauses" shows the summary with citations and the count of rejected model items.
4. In Analytics, the AI observability panel lists calls, errors, fallbacks by class, and estimated cost. The evaluation panels show saved reports only. Refreshing the page never starts a run.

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

1. From a network that allows `openrouter.ai`, and with approval, rerun `evaluation/provider_comparison.py --live`, then record the OpenRouter results in `docs/EVALUATION.md`. Groq, OpenAI, and Anthropic are deferred.
2. Run the live evaluation three times and report the variance, since one run is not a rate. This also measures the revised conflict prompt.
3. With approval, run the live Gemini pipeline once on the Phase 5 held-out split. Only the extractive path has been measured there.
4. Have someone other than the rule author write a new held-out set, since the Phase 5 held-out contracts share the author's phrasing.
5. Done in Phase 6 (dev split only): paraphrase synonyms and no quoted headings. Next, write a fresh held-out set to measure it independently.
6. Have a person review faithfulness and risk findings, replacing the automated proxy. The dashboard has a human-review slot that reads "none recorded".
7. Add a real "task complete" control so the North Star metric is measurable.
8. Add authentication and abuse limits before any public model key.
9. Durable storage, comparison, and drafting only after those controls exist.
