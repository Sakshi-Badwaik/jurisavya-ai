# Product requirements

## Executive summary

Jurisavya AI is a portfolio prototype of an AI product for contract review. A reviewer selects one fictional agreement and gets quoted answers, a clause table, and a prioritized risk list. The product is meant to show how an AI product manager scopes grounding, evaluation, and operating limits. It is not a production legal service.

## Problem statement

Legal, procurement, and compliance teams spend time hunting for obligations and risk language in agreements. The hypothesis is that showing the supporting sentence next to an answer makes that first pass faster. This is a hypothesis until customer research says otherwise.

## Product vision

Make the first pass of a contract review faster and easier to check, without pretending the software is a lawyer.

## Personas

- In-house counsel who needs a map of a draft before a full read
- Contract managers comparing commercial terms
- Procurement and compliance reviewers
- A business owner reading a vendor agreement
- Legal operations teams tracking review volume

## Job to be done

When I review a contract, I want the obligations, key terms, and possible risks, each tied to a sentence in that contract, so I can decide what a lawyer should read first.

## Hypotheses

- Reviewers will trust an answer more when the quote is visible.
- An explicit "not found" is more useful than a guessed clause.
- A severity label helps sequencing only if it is framed as priority, not as a legal verdict.
- Teams will not adopt a tool that mixes facts from two contracts in one answer.

## User journey

1. Open the Overview and see real counts, or an empty state, with a five-step guide that can be dismissed and a sample walkthrough that needs no key.
2. Open a document from the library.
3. Ask a question and read the quote, or see the abstention sentence.
4. Run clause extraction and check anything marked not found.
5. Read potential risks and the review question on each one.
6. Leave feedback. The analytics screen shows that feedback and the measured golden-set scores.

## Functional requirements

- Upload PDF, DOCX, and TXT up to 4 MB, reject duplicates by hash, and delete a document with its chunks.
- Answer from the selected document only, with citations, or abstain.
- Extract the commercial fields listed in the contract screen. Missing fields stay not found.
- Flag the agreed risk categories only when the rule matches, with evidence.
- Record questions, latency, feedback, and cloud usage when a local database is in use.
- Serve the same three contracts in a stateless hosted demo without uploads.
- Show saved evaluation results on a benchmarking screen, grouped by dataset, with result types labeled. Never compare across datasets. Never show an unmeasured provider as 0%.
- Preview a live benchmark (cases, requests, cost when known, limitations) without starting it. Live runs need explicit approval and the command line.
- Label every answer as Semantic RAG, Lexical RAG + cloud generation, Extractive answer, Extractive fallback, or Guardrail, add "Insufficient evidence" to abstentions, and explain any fallback.

## Product experience requirements (Phase 6)

- Design tokens: navy #0F172A, slate #1E293B, gold #C9A96E, background #F8FAFC, surface #FFFFFF, text #0F172A and #64748B, success #15803D, warning #B45309, critical #B91C1C. System fonts, no framework.
- Two navigation groups (Workspace and AI Intelligence), a mobile menu, and no non-functional items.
- Text contrast meets WCAG AA; keyboard users can reach every control with a visible focus ring; a skip link leads to the content.
- No horizontal overflow at 390 px. Destructive actions ask for confirmation.
- Every screen is covered by `scripts/browser_acceptance.py`.

## Non-functional requirements

- Runs on an 8 GB Apple Silicon laptop without a local model or Docker.
- No external database.
- Secrets stay in `.env` and out of Git.
- Document text is rendered as text, not HTML.
- Hosted mode cannot be flipped into an open upload endpoint by a wrong `APP_MODE`.

## MVP scope

The working path is upload, extract, ask, cite, and review risks. Cloud AI, the golden set, analytics, the write-up, and the hosted demo are included. Accounts, durable hosted storage, and drafting are out of scope.

## Prioritization

P0 is the local review path and the tests that protect it. P1 is optional Gemini, analytics, evaluation, and the hosted demo. P2 is authentication, contract comparison, drafting, and verified legal research.

## Acceptance criteria

- The app starts with `python -m uvicorn app:app --reload`.
- A fictional contract can be uploaded, queried, analyzed, and deleted.
- An unsupported question returns the abstention sentence.
- Risk findings that quote the document use text that is actually in the document.
- Hosted mode returns 403 for upload and delete.
- The golden set meets the stated targets on the fictional corpus, and the report says so only after a real run.
- The browser acceptance script passes on desktop and mobile with no console errors, CSP violations, or failed requests.

## Portfolio release requirements (Phases 7 and 8)

- The public demo runs on Vercel's native FastAPI support with `APP_MODE=hosted`, `AI_ENABLED=false`, no API keys, and no database.
- A visible "Portfolio demonstration" banner says hosted answers are quoted extracts, not live LLM output, and that cloud AI and semantic RAG are available locally.
- Hosted mode ignores AI override headers and environment variables, refuses Studio, upload, delete, and index calls, writes nothing, and shows only saved evaluation results.
- The function bundle excludes tests, docs, scripts, and development datasets, but keeps every file hosted mode reads.
- Release acceptance: all tests pass, golden 31/31, dev 13/13, replay 17/17, browser acceptance and the read-only hosted bundle smoke test pass, and a secret scan of tracked files and history finds nothing.
- README, case study, demo script, and deployment runbook make no claim of legal accuracy, usage, or validated business outcomes.

## v1.1 requirements: hosted AI copilot and general legal knowledge

- Legal Copilot offers three modes: Document intelligence (grounded, cited, abstains), General legal knowledge (model explanation of a legal concept, no document), and Extractive document review (no model, no key).
- General answers are labeled as general information, not derived from the selected contract, and not legal advice. They never name statutes, cases, or citations, state legal figures, or give advice; an answer that does is withheld.
- Without a connected provider, General legal knowledge says so and does not answer.
- Hosted bring-your-own-key exists behind `HOSTED_BYOK_ENABLED`, off by default. With it, hosted visitors can connect, test, activate, and disconnect their own Gemini or OpenRouter key. The operator's keys are never used or exposed.
- Keys stay session-only and request-scoped: never in SQLite, browser storage, logs, URLs, responses, or Git.
- Hosted requests stay stateless. Uploads, deletion, and indexing stay refused. Hosted retrieval is lexical over the bundled fictional contracts.
- Hosted AI requests are rate limited per connection. The limit is documented as per-instance, not distributed.
- Acceptance: all v1.0.0 tests and browser checks still pass; new tests cover BYOK, credential isolation, authorization, general knowledge, grounding, provider failures, and hosted security.
- Release gate for turning the flag on in production: the owner accepts or resolves the rate-limit and authentication items in `docs/DEPLOYMENT.md`.

## Success metrics

North Star: the percentage of contract-review tasks that finish with a verified supporting excerpt.

- Numerator: review tasks whose answer or extracted field shows an excerpt that matches the source text and was accepted by the reviewer.
- Denominator: review tasks the user started, including tasks that correctly abstained.
- How to measure: local `query_events`, citation checks, and feedback. A positive abstention counts as a successful task because the product refused to guess. The current build records the raw events. It does not yet record a reviewer's explicit "task complete" mark, so the North Star cannot be reported as a single production number yet.

Guardrails: citation correctness on the golden set, abstention on unanswerable questions, and zero uploaded files in the hosted demo.

## Risks and dependencies

- Lexical retrieval misses paraphrases that share no content words. Semantic retrieval needs a paid API key and a re-embed when the model changes.
- Rule-based extraction will miss clauses that are worded differently from the patterns.
- A public cloud key would need rate limits that this prototype does not have. v1.1 hosted BYOK avoids operator keys entirely, but its per-instance rate limit is not distributed protection.
- General legal knowledge is unverified model output; pattern checks do not catch factual errors.
- The golden set is written against three known fictional documents, so a perfect score does not predict performance on arbitrary contracts.

## Out of scope

Authentication, multi-user workspaces, hosted persistence, contract comparison, drafting, OCR, and citing real statutes or cases.
