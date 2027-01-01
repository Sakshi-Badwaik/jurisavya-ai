# Demo script

A three-minute walkthrough for a recruiter, hiring manager, or product interview. It uses only the three bundled fictional contracts. There are two versions: the **hosted extractive demo** (the public Vercel link, no AI model) and the **full local AI demo** (your machine, with Gemini and your own key).

## Before you start

**Hosted extractive demo**

- Open the public URL in a private window so the onboarding guide and session counters start fresh.
- Say early that this version calls no AI model. Answers are quoted extracts found by local lexical retrieval, and findings come from rules. Do not describe them as LLM output.

**Full local AI demo**

```bash
source .venv/bin/activate
python -m uvicorn app:app --port 8001
```

- Open http://127.0.0.1:8001 in a private window.
- Either set `AI_ENABLED=true` and a Gemini key in `.env` before starting, or open **AI Model Studio**, choose Gemini, paste your key, grant consent, press **Test connection**, then **Activate**. A Studio key lives in that tab only and is never shown on screen after entry.
- Each cloud answer sends the question and a few contract excerpts to Google. Use only the bundled synthetic contracts, and do not share your screen while typing a key.
- Rehearse once. If the network blocks the provider, the app shows a labeled extractive fallback; that is a feature worth showing, not a failure to hide.

## The walkthrough

### 0:00 – 0:20 · The problem

> "Contract review starts with a slow first pass: finding obligations, money terms, dates, and the clauses a lawyer needs to read. Chatbots can speed that up, but they answer confidently even when the contract is silent, and they rarely show where an answer came from. Jurisavya AI's product bet is simple: show the quote, or abstain."

Point to the disclaimer: the product gives legal information, not legal advice, and every contract here is fictional.

### 0:20 – 0:35 · Overview

Open **Overview**. Point to the mode label in the top bar:

- Hosted: "Hosted demo · extractive", plus the portfolio banner explaining that no model is called here.
- Local with AI: the active provider and model.

> "Every answer in this product says which path produced it. You never have to guess whether a model was involved."

### 0:35 – 0:50 · Document Library

Open **Document Library**. Show the three bundled contracts (PDF, DOCX, TXT), their processing status, and **Preview** on the vendor services agreement.

- Local: mention drag-and-drop upload, duplicate detection, file-signature checks, and the semantic index status.
- Hosted: point to the note that uploads, deletion, and indexing are off in the public demo.

### 0:50 – 1:30 · Legal Copilot and citations

Open **Legal Copilot**, select the mutual NDA, and ask:

1. "What is the governing law?" Expand the citation to show the exact quote with page and section. Point to the source label (Extractive in hosted mode; Semantic RAG locally with Gemini).
2. "What is the weather on Mars?" The answer is **Insufficient evidence**.

> "Refusing to guess is the most important behavior here. An answer only appears if every citation matches the contract word for word and every number in it appears in a cited quote."

Local AI demo only: ask a paraphrase such as "Which jurisdiction's rules apply?" and note that semantic retrieval handles wording the lexical baseline misses. That paraphrase is one of the cases where the measured extractive baseline failed and Gemini passed.

### 1:30 – 1:55 · Contract Intelligence

Open **Contract Intelligence** on the vendor services agreement and press **Review contract**. Click two provisions, such as payment terms and limitation of liability.

> "There are 17 provisions, each labeled detected, not detected, or uncertain, with the excerpt that supports it. 'Not detected' is a real answer, not a blank."

### 1:55 – 2:20 · Risk Intelligence

Open **Risk Intelligence** and press **Assess potential risks**. Filter by High, then open a finding to show its quoted evidence.

> "High, Medium, and Low are review priorities, not legal conclusions. There is no overall safety score, because that would imply a verdict the product cannot give."

If time allows, switch to the NDA and show a conflict finding that quotes both clauses.

### 2:20 – 2:45 · Studio, benchmarking, and evaluation

- **Local:** open **AI Model Studio** briefly. Gemini or OpenRouter, a per-tab key, explicit consent, free-only OpenRouter, and named failure recovery.
- **Hosted:** say that Studio is deliberately absent in public, because a public demo with cloud AI would need authentication and abuse limits first.

Open **Model Benchmarking**:

> "On the original 25-question synthetic set, the extractive baseline passed 12 and Gemini semantic RAG passed 24, with 100% abstention on unanswerable questions for both. OpenRouter shows 'Not measured — network restricted', because a blocked connection is not a model failure and I will not score it as zero."

Optionally press **Run golden set now** (offline, 31 cases, nothing saved).

### 2:45 – 3:00 · Responsible AI and decisions

Open **Responsible AI**.

> "The decisions I'd highlight: extractive mode as the default so the product works with no key; verification before display; a read-only hosted mode that refuses uploads and cloud calls even if someone sends the right headers; and evaluation reported by dataset, with a held-out split I measured once and did not tune against. The numbers come from a small synthetic set I wrote, so they are consistency checks, not legal accuracy claims."

Close with your role: product requirements, constraints, architecture preferences, prioritization, acceptance criteria, and release decisions, with AI-assisted engineering in Cursor.

## Likely questions

| Question | Short answer |
| --- | --- |
| Is the hosted demo using AI? | No. It shows the grounded extractive baseline and the rule engines. Cloud AI runs locally with consent. |
| Why not a vector database? | A handful of chunks per contract fit in SQLite; exact NumPy cosine similarity is simpler and loses nothing at this size. |
| How do you know answers are right? | Automated checks on small synthetic datasets, plus citation verification at runtime. No lawyer has reviewed the results, and the docs say so. |
| What would you build next? | A held-out set written by someone else, human review of a sample, an OpenRouter comparison from an open network, and repeated live runs to measure variance. |
| Could this be a business? | Possibly, as a first-pass review workspace. The pricing and ROI figures in the business case are hypotheses, not validated results. |

## If something goes wrong

- **The provider is unreachable locally:** the answer arrives as a labeled extractive fallback with the reason. Say that this is graceful degradation working as designed.
- **The hosted site is slow on first load:** the serverless function is starting cold; refresh once.
- **Anything looks off:** switch to the screenshots in [PRODUCT_EXPERIENCE.md](PRODUCT_EXPERIENCE.md).
