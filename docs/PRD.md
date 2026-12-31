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

1. Open the dashboard and see real counts, or an empty state.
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

## Success metrics

North Star: the percentage of contract-review tasks that finish with a verified supporting excerpt.

- Numerator: review tasks whose answer or extracted field shows an excerpt that matches the source text and was accepted by the reviewer.
- Denominator: review tasks the user started, including tasks that correctly abstained.
- How to measure: local `query_events`, citation checks, and feedback. A positive abstention counts as a successful task because the product refused to guess. The current build records the raw events. It does not yet record a reviewer's explicit "task complete" mark, so the North Star cannot be reported as a single production number yet.

Guardrails: citation correctness on the golden set, abstention on unanswerable questions, and zero uploaded files in the hosted demo.

## Risks and dependencies

- Lexical retrieval misses paraphrases that share no content words. Semantic retrieval needs a paid API key and a re-embed when the model changes.
- Rule-based extraction will miss clauses that are worded differently from the patterns.
- A public cloud key would need rate limits that this prototype does not have.
- The golden set is written against three known fictional documents, so a perfect score does not predict performance on arbitrary contracts.

## Out of scope

Authentication, multi-user workspaces, hosted persistence, contract comparison, drafting, OCR, and citing real statutes or cases.
