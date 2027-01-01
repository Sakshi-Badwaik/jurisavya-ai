# Jurisavya AI

**Legal Intelligence. Delivered with Clarity.**

Jurisavya AI is an evidence-backed contract review workspace, built as an AI product management portfolio project. It answers questions about a contract, extracts key provisions, and flags potential risks, and every result either quotes the contract or says that nothing was found. It runs fully offline without an API key, and can use Google Gemini or OpenRouter when you choose to.

> **Live demo:** [jurisavya-ai.vercel.app](https://jurisavya-ai.vercel.app/) (verified 1 Jan 2027). The public demo is extractive and rule-based only: no AI model is called, and uploads are off. Cloud AI and semantic RAG run in the local version.

> **Not legal advice.** Jurisavya AI provides AI-assisted document analysis and legal information. It is not a substitute for advice from a qualified legal professional. All findings should be independently reviewed. Every document in this repository is fictional.

![Overview](docs/screenshots/overview-desktop.png)

## Why it exists

Reviewing a contract starts with a slow first pass: finding the obligations, dates, money terms, and the clauses that need a lawyer's attention. Generic chatbots can speed that up, but they answer fluently even when the contract is silent, and they rarely show where an answer came from. Reviewers then have to re-check everything.

Jurisavya AI explores a different product bet: **show the quote or abstain.** An answer that cannot be tied to the contract text is not shown.

**Who it is for (target personas, not validated customers):** in-house counsel mapping a draft before a full read, contract managers comparing commercial terms, procurement and compliance reviewers, and business owners reading vendor paper.

**Value proposition (a hypothesis):** a reviewer sees the clause, the exact quote, and the open question in one pass, so reading time goes to the paragraphs that matter.

## What it does

| Area | What you get |
| --- | --- |
| Legal Copilot | Questions about one selected contract. Answers quote the contract with page, section, and paragraph references, or say "Insufficient evidence". Each answer is labeled Semantic RAG, Lexical RAG + cloud generation, Extractive, Extractive fallback, or Guardrail. |
| Document Library | Upload PDF, DOCX, or TXT (local only), duplicate detection, preview, semantic index status, delete with confirmation. |
| Contract Intelligence | 17 provisions (parties, dates, payment, termination, liability, indemnification, IP, governing law, disputes, renewal, and more), each "Provision detected", "Provision not detected", or "Uncertain — requires review", with the supporting excerpt. |
| Risk Intelligence | Potential risks prioritized High, Medium, or Low as a review priority, never a legal verdict. Conflicts quote both clauses. Drafting notes are listed separately and never used as evidence. |
| AI Model Studio | Local only. Choose Gemini or OpenRouter, bring your own key for one browser tab, discover free models, test the connection, activate or disconnect. |
| AI Analytics | Cloud requests, fallbacks by cause, latency percentiles, tokens, and estimated, provider-reported, and billed cost kept apart. Unknown cost stays "Unknown". |
| Model Benchmarking | Saved evaluation results by dataset: historical live, offline, mocked, replay, and human-reviewed (none yet). OpenRouter reads "Not measured — network restricted", never 0%. |
| Responsible AI | The limits of each mode, stated in the product. |

<table>
<tr>
<td><img src="docs/screenshots/copilot-desktop.png" alt="Legal Copilot with expandable citations" width="100%"></td>
<td><img src="docs/screenshots/risk-desktop.png" alt="Risk Intelligence with quoted evidence" width="100%"></td>
</tr>
<tr>
<td><img src="docs/screenshots/benchmarks-desktop.png" alt="Model Benchmarking grouped by dataset" width="100%"></td>
<td><img src="docs/screenshots/copilot-mobile.png" alt="Legal Copilot on a phone" width="60%"></td>
</tr>
</table>

More screens and a walkthrough: [docs/PRODUCT_EXPERIENCE.md](docs/PRODUCT_EXPERIENCE.md).

## Architecture

One FastAPI process serves a Jinja page, vanilla JavaScript, and JSON routes. There is no frontend framework, no external database, no vector database, and no local model.

```mermaid
flowchart LR
  browser[Browser: HTML, CSS, vanilla JS]
  api[FastAPI routes]
  services[Parsing, retrieval, citation checks, rule engines]
  sqlite[(SQLite: local mode)]
  samples[Bundled synthetic contracts: hosted mode]
  gemini[Google Gemini: optional]
  openrouter[OpenRouter: optional, local only]
  browser --> api --> services
  services --> sqlite
  services --> samples
  services -. consent and key required .-> gemini
  services -. consent and key required .-> openrouter
```

### RAG pipeline

1. **Ingest:** validate type, size, and file signature; extract text with page numbers (PDF) or paragraph numbers (DOCX, TXT); chunk by section.
2. **Retrieve:**
   - *Semantic (cloud):* Gemini embeddings per chunk, cached in SQLite, ranked by exact NumPy cosine similarity within the selected document only.
   - *Lexical (offline):* stemmed word overlap with a small contract-synonym table; headings are never quoted.
3. **Generate (cloud, optional):** the model answers from the retrieved chunks only, as structured JSON with citations.
4. **Verify:** every citation must appear word for word in its chunk, every number in the answer must appear in a cited quote, no verdict language is allowed, and a reported conflict must cite both clauses.
5. **Degrade gracefully:** if generation fails or verification rejects the answer, the user sees a labeled extractive quote and the reason. No other provider is tried silently.

### Multi-provider AI and BYOK

- **Providers:** Gemini (generation and embeddings) and OpenRouter (generation only). Generation and retrieval are configured independently, so OpenRouter can answer over Gemini semantic retrieval or over local lexical retrieval.
- **Free-only OpenRouter:** only `openrouter/free` and verified `:free` models are allowed; an answer is discarded if OpenRouter reports a charge.
- **Bring your own key:** a key entered in AI Model Studio stays in that browser tab's memory and is sent in a header with each AI request after explicit consent. It is never written to the database, logs, browser storage, or URLs. Reloading the page forgets it. Locally this is always available; on the hosted demo only when the operator sets `HOSTED_BYOK_ENABLED=true` (v1.1, off by default).
- **Failure recovery:** network restrictions, TLS interception, outages, rejected keys, rate limits, and quota errors are named, classified as connection, quality, or policy failures, and offered three recovery actions: change provider, test connection, or continue in extractive mode. TLS verification is never disabled.

### Copilot modes (v1.1)

Legal Copilot has three modes, chosen per browser tab:

- **Document intelligence:** answers about the selected contract, with retrieval, verified citations, and abstention. Unchanged from v1.0.0.
- **General legal knowledge:** the connected model explains a legal concept or term, such as "What is litigation?". The answer is labeled "General legal information. Not derived from your selected contract. Not legal advice." It has no citations. An answer that names a statute, case, or citation, states a legal time limit, amount, or percentage, or tells the reader what to do is withheld, because none of that can be verified here. Without a connected provider, the mode says so and does not answer.
- **Extractive document review:** quotes the contract with no model and no key.

### Local and hosted modes

| | Local | Hosted portfolio demo (Vercel) |
| --- | --- | --- |
| Documents | Bundled samples and your synthetic uploads | Three bundled synthetic contracts, read-only |
| Answers | Extractive by default; Gemini or OpenRouter with consent | Extractive and rule-based by default |
| Cloud AI from `.env` | Available | Off, even if keys are present in the environment |
| Studio, BYOK, general legal knowledge | Available | Off by default. With `HOSTED_BYOK_ENABLED=true`: the user's own key only, never the operator's; lexical retrieval only; rate limited per connection |
| Uploads, delete, indexing | Available | Refused with 403 |
| Storage | SQLite in `data/` | Nothing written; activity counters live in the browser tab |
| Evaluations | Offline runs on demand; live runs from the command line with approval | Saved results only |

Hosted mode turns on when `VERCEL` is set or `APP_MODE=hosted`, and cannot be switched off by request headers or other environment variables. `HOSTED_BYOK_ENABLED=true` is the only switch that lets hosted requests reach a provider, and then only with a key the user sends; uploads, deletion, and indexing stay refused. Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Responsible AI

- Quote the source or abstain; never invent clauses, statutes, or scores.
- Severity is a review priority, not a legal conclusion. There is no overall "safety" score.
- Documents are treated as data: planted instructions aimed at AI systems are skipped and never quoted as evidence.
- Cloud calls need consent. The hosted demo makes none unless bring-your-own-key is enabled and the user connects their own key.
- General legal knowledge is labeled as general information, carries no citations, and is withheld if it names authorities, states legal figures, or gives advice.
- Synthetic documents only. Free tiers may log submitted text.

More: [docs/RESPONSIBLE_AI.md](docs/RESPONSIBLE_AI.md).

## Evaluation results

All datasets are small, synthetic, and written by the same author as the rules and prompts, so these are consistency checks on a fictional corpus, not accuracy claims. No result has been reviewed by a lawyer.

**Historical live comparison (original 25-question dataset, 31 Dec 2026, Gemini `gemini-3.5-flash-lite` with `gemini-embedding-2` at 768 dimensions):**

| | Extractive baseline | Gemini semantic RAG |
| --- | --- | --- |
| Cases passed | 12/25 | 24/25 |
| Answer correctness | 24% | 100% |
| Citation correctness | 24% | 94% |
| Abstention on unanswerable questions | 100% | 100% |
| Risk precision / recall | 79% / 83% | 100% / 100% |

That run made 53 calls with 0 errors, used about 33,000 tokens, and had a 2.1 s median latency. The paid-tier-equivalent estimate was $0.0375; the billed cost is unknown.

**Other measured results (offline unless stated):**

| Check | Result |
| --- | --- |
| Gemini vs OpenRouter, 5 core cases (1 Jan 2027, live, approved) | Gemini 5/5, median 3.1 s. OpenRouter: **not measured — network restricted** (the test network intercepts TLS to openrouter.ai; connection failures are not scored as model errors). |
| Golden set, bundled samples | 31/31 |
| Dev split, Phase 5 dataset (tuned against) | 13/13 |
| Held-out split, Phase 5 dataset (measured once, not rerun) | 11/19, extractive |
| Original dataset, extractive baseline today | 14/25 |
| Replay of recorded live answers through the current verifier | 17/17 |
| Automated tests | v1.0.0: 186 passed (95 offline, 91 mocked provider tests). v1.1 branch: 220 passed, adding 34 hosted BYOK and general-knowledge tests. No network. |
| Browser acceptance, desktop, mobile, hosted, and hosted BYOK | v1.0.0: 89/89. v1.1 branch: 106/106 |
| Hosted smoke test from a read-only Vercel-like bundle | v1.0.0: 27/27. v1.1 branch: 28/28 |

Method, caveats, and every saved report: [docs/EVALUATION.md](docs/EVALUATION.md).

## Run it locally

Requires Python 3.14.

```bash
git clone https://github.com/Sakshi-Badwaik/jurisavya-ai.git
cd jurisavya-ai
python3.14 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
python -m uvicorn app:app --reload
```

Open http://127.0.0.1:8000 (add `--port 8001` if 8000 is busy). The first start creates `data/jurisavya.db` and imports three fictional contracts. No key is needed. API docs are at `/docs`.

### Optional cloud AI

Copy `.env.example` to `.env` (never commit it) and fill in placeholders only when you want live calls:

```bash
AI_ENABLED=true
GEMINI_API_KEY=your-gemini-key
GEMINI_MODEL=gemini-3.5-flash-lite
GEMINI_EMBEDDING_MODEL=gemini-embedding-2
EMBEDDING_DIMENSIONS=768
# Optional OpenRouter generation
OPENROUTER_API_KEY=your-openrouter-key
OPENROUTER_FREE_ONLY=true
```

Or leave `.env` alone and use **AI Model Studio** with your own key for one browser tab. Cost figures appear only if you add per-million prices after checking the provider's current price card.

### Tests and checks

```bash
python -m pytest                          # offline and mocked, no network
python -m evaluation.release_checks       # tests plus golden set, saves the record the app shows
python scripts/hosted_bundle_smoke.py     # hosted mode from a read-only Vercel-like bundle
python scripts/browser_acceptance.py      # headless Chrome, needs a local Google Chrome
```

Live evaluations never run automatically. They need keys, explicit approval, and `--live`.

## Deployment

The public demo targets Vercel's native FastAPI support: `app.py` exposes `app`, `.python-version` is 3.14, and `vercel.json` only trims tests, docs, and scripts from the function bundle. Environment: `APP_MODE=hosted`, `AI_ENABLED=false`, no API keys, no database. Step-by-step runbook: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

The production deployment at [jurisavya-ai.vercel.app](https://jurisavya-ai.vercel.app/) passed the post-deployment smoke tests on 1 Jan 2027. It reports hosted mode with AI off, refuses Studio, upload, delete, and index requests with 403 even when fake key and consent headers are sent, serves the security headers on pages and assets, and shows no browser console errors. Its API responses, page, and static assets match a local hosted-mode run of the same commit.

v1.1 adds an optional hosted bring-your-own-key mode. It is off unless `HOSTED_BYOK_ENABLED=true` is set in Vercel, and it should stay off until the security requirements in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md#hosted-bring-your-own-key-v11) are accepted.

## Limitations

- A portfolio prototype, not a legal product. No claim of legal accuracy.
- Evaluation sets are small, synthetic, and author-written; no human review has been recorded.
- OpenRouter quality is unmeasured.
- Lexical retrieval misses many paraphrases; rules miss clauses worded far from their patterns.
- No accounts, multi-user workspaces, contract comparison, drafting, OCR, or legal research.
- The hosted demo forgets everything when the tab closes.
- Hosted bring-your-own-key has no user accounts, and its rate limit is per serverless instance, not distributed. Semantic retrieval is not available when hosted.
- General legal knowledge is unverified model output. The filters catch named authorities, figures, and advice by pattern, not by meaning, so some errors can pass.

## Roadmap

Next: a fresh held-out set written by someone other than the rule author, human review of a sample of answers, an OpenRouter comparison from an unrestricted network, and repeated live runs to measure variance. Commercial directions are hypotheses in [docs/ROADMAP.md](docs/ROADMAP.md).

## Documentation

| Document | What it covers |
| --- | --- |
| [Portfolio case study](docs/PORTFOLIO_CASE_STUDY.md) | The product story, decisions, results, and lessons |
| [Product requirements](docs/PRD.md) | Personas, JTBD, requirements, acceptance criteria, metrics |
| [Business case](docs/BUSINESS_CASE.md) | Positioning and monetization hypotheses, unit economics |
| [Architecture](docs/ARCHITECTURE.md) and [Decisions](docs/DECISIONS.md) | How it works and why |
| [Evaluation](docs/EVALUATION.md) | Datasets, methods, every measured result |
| [Responsible AI](docs/RESPONSIBLE_AI.md) | Grounding, privacy, injection, human review, residual risks |
| [Product experience](docs/PRODUCT_EXPERIENCE.md) | Design system and screens |
| [Demo script](docs/DEMO_SCRIPT.md) | A three-minute walkthrough |
| [Deployment](docs/DEPLOYMENT.md) and [Release checklist](docs/RELEASE_CHECKLIST.md) | Shipping the hosted demo |
| [Roadmap](docs/ROADMAP.md) | What comes next |

## How it was built

I defined the product requirements, constraints, architecture preferences, prioritization, acceptance criteria, and release decisions as the AI product manager. Implementation was AI-assisted, using Cursor.
