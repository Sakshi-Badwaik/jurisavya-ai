# Jurisavya AI

**Legal Intelligence. Delivered with Clarity.**

Jurisavya AI is an evidence-backed contract review workspace, built as an AI product management portfolio project. It answers questions about a contract, extracts key provisions, and flags potential risks. Every document result either quotes the contract or says that nothing was found. It runs fully offline without an API key. You can also connect Google Gemini, OpenRouter, or another provider with your own key.

> **Live demo:** [jurisavya-ai.vercel.app](https://jurisavya-ai.vercel.app/) (checked 1 Jan 2027). The public site is the hosted workspace. Operator AI is off. Answers stay extractive until a visitor connects their own key. An uploaded contract is held in the browser and is not stored on the server. Semantic retrieval is available in the local app.

> **Portfolio pitch:** [Jurisavya_AI_Pitch.pptx](Jurisavya_AI_Pitch.pptx). This page describes the workspace that is running now.

> **Not legal advice.** Jurisavya AI provides AI-assisted document analysis and legal information. It is not a substitute for advice from a qualified legal professional. All findings should be independently reviewed. Every document in this repository is fictional.

![Overview](docs/screenshots/v11-overview.png)

## Why it exists

Reviewing a contract starts with a slow first pass: finding the obligations, dates, money terms, and the clauses that need a lawyer's attention. Generic chatbots can speed that up, but they answer fluently even when the contract is silent, and they rarely show where an answer came from. Reviewers then have to re-check everything.

Jurisavya AI explores a different product bet: **show the quote or abstain.** An answer that cannot be tied to the contract text is not shown.

**Who it is for (target personas, not validated customers):** in-house counsel mapping a draft before a full read, contract managers comparing commercial terms, procurement and compliance reviewers, and business owners reading vendor paper.

**Value proposition (a hypothesis):** a reviewer sees the clause, the exact quote, and the open question in one pass, so reading time goes to the paragraphs that matter.

## What it does

| Area | What you get |
| --- | --- |
| Legal Copilot | **Talk to Document** answers one selected contract and quotes it, with page, section, and paragraph references, or says "Insufficient evidence". Each answer is labeled Semantic RAG, Lexical RAG + cloud generation, Extractive, Extractive fallback, or Guardrail. **Talk to Agent** asks the connected model a general legal question. It does not send the document, carries no citations, and is labeled general information. |
| Document Library | PDF, DOCX, or TXT, up to 4 MB. Scanned PDFs are not supported. Local mode stores uploads in SQLite. The hosted demo parses the file for this browser and does not write it to the server. Search and preview work for bundled examples and browser-held uploads. A browser-held upload can be removed from this browser. |
| Contract Intelligence | 17 provisions (parties, dates, payment, termination, liability, indemnification, IP, governing law, disputes, renewal, and more), each "Provision detected", "Provision not detected", or "Uncertain — requires review", with the supporting excerpt. |
| Risk Intelligence | Potential risks prioritized High, Medium, or Low as a review priority, never a legal verdict. Conflicts quote both clauses. Drafting notes are listed separately and never used as evidence. |
| AI Settings | Google Gemini, OpenRouter, OpenAI, Anthropic Claude, Groq, DeepSeek, Mistral, Together, xAI Grok, Cerebras, and Hugging Face. Bring your own key for one browser tab, list models, test the connection, connect, or disconnect. Optional browser memory keeps conversations and parsed documents on this device. API keys are never saved. |
| Responsible AI | The limits of each mode, stated in the product. |

<table>
<tr>
<td><img src="docs/screenshots/v11-talk-to-agent.png" alt="Talk to Agent labeled as general legal information" width="100%"></td>
<td><img src="docs/screenshots/v11-library-upload.png" alt="Document Library with a browser-held upload" width="100%"></td>
</tr>
<tr>
<td colspan="2"><img src="docs/screenshots/v11-copilot-mobile.png" alt="Talk to Document on a phone" width="40%"></td>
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
  samples[Bundled synthetic contracts]
  providers[Gemini, OpenRouter, and other providers: optional]
  browser --> api --> services
  services --> sqlite
  services --> samples
  services -. consent and a visitor or local key .-> providers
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

- **Providers:** Google Gemini, OpenRouter, OpenAI, Anthropic Claude, Groq, DeepSeek, Mistral, Together, xAI Grok, Cerebras, and Hugging Face. Gemini also supplies embeddings for local semantic retrieval. Hosted retrieval stays lexical.
- **Free-only OpenRouter:** only `openrouter/free` and verified `:free` models are allowed; an answer is discarded if OpenRouter reports a charge. Other providers can charge the account that owns the key.
- **Bring your own key:** a key entered in AI Settings stays in that browser tab's memory and is sent in a header with each AI request after explicit consent. It is never written to the database, logs, IndexedDB, localStorage, sessionStorage, or URLs. Reloading the page asks for the key again. Hosted mode always uses the visitor's key and never an operator key.
- **Failure recovery:** network restrictions, TLS interception, outages, rejected keys, rate limits, and quota errors are named, classified as connection, quality, or policy failures, and offered three recovery actions: change provider, test connection, or continue in extractive mode. TLS verification is never disabled.

### Copilot modes

Legal Copilot has two conversations in the current screen, chosen per browser tab:

- **Talk to Document:** answers about the selected contract, with retrieval, verified citations, and abstention. With no connected provider, the answer is an extractive quote and no model is called.
- **Talk to Agent:** the connected model explains a legal concept or term, such as "What is indemnification?". The answer is labeled "General legal information. Not derived from your documents. Not legal advice." It has no citations, and the document is not sent. An answer that names a statute, case, or citation, states a legal time limit, amount, or percentage, or tells the reader what to do is withheld, because none of that can be verified here. Without a connected provider, the mode says so and does not answer.

The composer can switch among providers already connected in that tab. Gemini is the default. OpenRouter stays in free-only mode. Other providers can charge the account that owns the key. Jurisavya AI does not pay those charges.

### Local and hosted modes

| | Local | Hosted portfolio demo (Vercel) |
| --- | --- | --- |
| Documents | Bundled samples and your synthetic uploads | Bundled examples, plus temporary browser-held uploads |
| Answers | Extractive by default; a connected provider with consent | Extractive until the visitor connects their own key |
| Cloud AI from `.env` | Available when `AI_ENABLED=true` | Off. Operator keys are not loaded |
| AI Settings and Talk to Agent | Available | On, visitor key only, lexical retrieval, rate limited per instance |
| Disk uploads, delete, indexing | Available | Refused with 403. Session parse is not stored on the server |
| Storage | SQLite in `data/` | Nothing written; activity counters live in the browser tab |
| Evaluations | Offline runs on demand; live runs from the command line with approval | Saved results only |

Hosted mode turns on when `VERCEL` is set or `APP_MODE=hosted`. Visitors can connect their own key. `HOSTED_BYOK_ENABLED`, `WORKSPACE_ACCESS_TOKEN`, and `HOSTED_ADMIN_AI_ENABLED` do not load or unlock operator keys. Disk uploads, deletion, and indexing stay refused. Details: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Responsible AI

- Quote the source or abstain; never invent clauses, statutes, or scores.
- Severity is a review priority, not a legal conclusion. There is no overall "safety" score.
- Documents are treated as data: planted instructions aimed at AI systems are skipped and never quoted as evidence.
- Cloud calls need consent and a key the visitor entered. The hosted demo never uses an operator key.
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
| Automated tests | v1.0.0: 186 passed (95 offline, 91 mocked provider tests). Current branch: 220 passed, adding hosted bring-your-own-key and general-knowledge tests. No network. |
| Browser acceptance, desktop, mobile, hosted, and hosted bring-your-own-key | v1.0.0: 89/89. Current branch: 106/106 |
| Hosted smoke test from a read-only Vercel-like bundle | v1.0.0: 27/27. Current branch: 28/28 |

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

Or leave `.env` alone and use **AI Settings** with your own key for one browser tab. Cost figures appear only if you add per-million prices after checking the provider's current price card.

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

Checked on 1 Jan 2027, the live site at [jurisavya-ai.vercel.app](https://jurisavya-ai.vercel.app/) is this hosted workspace. `GET /api/health` reports hosted mode, operator AI off, bring-your-own-key on, and no access gate. `GET /api/config` reports AI Settings on, temporary browser-held documents on, disk uploads off, semantic retrieval off, and extractive answers until a visitor connects a key. Operator keys are not loaded. Disk upload, deletion, and indexing stay refused. There is no access code.

An earlier check the same day described the v1.0.0 deployment, which kept AI Settings and uploads off. That description does not match the site now.

## Limitations

- A portfolio prototype, not a legal product. No claim of legal accuracy.
- Evaluation sets are small, synthetic, and author-written; no human review has been recorded.
- OpenRouter quality is unmeasured.
- Lexical retrieval misses many paraphrases; rules miss clauses worded far from their patterns.
- No accounts, multi-user workspaces, contract comparison, drafting, OCR, or legal research.
- Browser memory is optional, stays on this device, and is not synced. API keys are never included. Without it, a refresh forgets uploads and conversations.
- Hosted bring-your-own-key has no user accounts, and its rate limit is per serverless instance, not distributed. Semantic retrieval is not available when hosted.
- General legal knowledge is unverified model output. The filters catch named authorities, figures, and advice by pattern, not by meaning, so some errors can pass.

## Roadmap

Next: a fresh held-out set written by someone other than the rule author, human review of a sample of answers, an OpenRouter comparison from an unrestricted network, and repeated live runs to measure variance. Commercial directions are hypotheses in [docs/ROADMAP.md](docs/ROADMAP.md).

## Documentation

| Document | What it covers |
| --- | --- |
| [Portfolio pitch](Jurisavya_AI_Pitch.pptx) | Ten-slide portfolio presentation |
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
