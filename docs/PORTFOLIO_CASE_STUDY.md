# Jurisavya AI: portfolio case study

**Legal Intelligence. Delivered with Clarity.**

An AI product management case study about building a contract review product that shows its evidence or abstains. Every contract in it is fictional. Throughout, **Measured** marks results from saved evaluation files or test runs, and **Hypothesis** marks beliefs that no customer has validated.

## My role

I worked as the AI product manager. I wrote the requirements, set the constraints (no external database, no vector database, no local models, no paid subscriptions, synthetic documents only), chose the architecture preferences, prioritized scope phase by phase, defined acceptance criteria, approved or declined every live API call, and made the release decisions. Engineering was AI-assisted, with Cursor as the implementation partner working to those specifications. I reviewed the outcomes against the acceptance criteria, and asked for changes when the evidence did not support a claim.

## 1. Executive summary

Jurisavya AI is a contract review workspace. A reviewer picks one contract and gets quoted answers, 17 extracted provisions, and a list of potential risks, each tied to a sentence in that contract or explicitly marked as not found. It runs offline with an extractive baseline, and optionally uses Google Gemini (semantic RAG) or OpenRouter (free models only) with consent.

- **Measured:** on a 25-question synthetic set, Gemini semantic RAG passed 24 cases and the extractive baseline passed 12. Both abstained correctly on 8 of 8 unanswerable questions.
- **Measured:** the release candidate passes 186 automated tests, a 31-case golden set, 89 browser acceptance checks, and a 27-check hosted smoke test, all without network access.
- **Hypothesis:** a visible quote and a reliable "not found" make a first-pass review faster and easier to trust.

The public demo at [jurisavya-ai.vercel.app](https://jurisavya-ai.vercel.app/) is deliberately limited: it calls no model and accepts no uploads.

## 2. Customer problem

Legal, procurement, and compliance teams spend the first pass of a contract review locating obligations, money terms, dates, and risky language. General-purpose chatbots can shorten that search, but three problems make their output hard to use in legal work:

1. They answer fluently when the contract is silent.
2. They rarely show the exact sentence an answer came from, so the reviewer has to re-read anyway.
3. Uploading a client contract to a public model raises confidentiality questions.

**Hypothesis:** the bottleneck is not reading speed but *trust*. If every statement is tied to a checkable quote, reviewers can skip re-verification for most of it. This has not been tested with customers.

## 3. Personas and jobs to be done

| Persona | Job to be done |
| --- | --- |
| In-house counsel | "Before I read a draft in full, show me where the liability, indemnity, and termination terms are, so I know where to focus." |
| Contract manager | "Tell me the payment terms, renewal, and notice periods, with the clause, so I can compare them against our standard." |
| Procurement or compliance reviewer | "Flag what needs legal attention in vendor paper, and tell me what is missing." |
| Business owner | "Explain what this agreement commits me to, in plain language, without pretending to be my lawyer." |

The core job: *When I review a contract, I want the obligations, key terms, and possible risks, each tied to a sentence in that contract, so I can decide what a lawyer should read first.*

These personas are reasoned assumptions, not interview findings.

## 4. Vision

Make the first pass of a contract review faster and easier to check, without pretending the software is a lawyer. The product earns trust by showing evidence, and keeps it by admitting what it cannot find.

## 5. MVP prioritization

I scoped the MVP around one question: *what is the smallest product that proves "quote or abstain" works?*

| In the MVP | Why |
| --- | --- |
| Single-document Q&A with citations | The core value; isolation prevents mixing facts from two contracts |
| Extractive baseline with no model | Works with no key, no cost, no network; a fair baseline to measure AI against |
| Provision extraction and rule-based risk review | Structured output a reviewer can scan in seconds |
| Golden-set evaluation | Regression protection from day one |
| Read-only hosted demo | Lets anyone try it without any data or cost risk |

| Deferred | Why |
| --- | --- |
| Authentication, multi-user workspaces | Needed for a real product, not for proving the core behavior |
| Contract comparison, drafting, legal research | Each needs its own evaluation set and risk review |
| OCR | Scanned PDFs add an error source that would blur the grounding results |
| Public cloud AI | Needs access control and abuse limits first |

Later phases were sequenced by risk: prove grounding offline, then add Gemini and measure the lift, then add a second provider and failure handling, then improve the experience, then prepare the release.

## 6. Requirements

Selected requirements and their acceptance criteria (full list in [PRD.md](PRD.md)):

| Requirement | Acceptance criterion |
| --- | --- |
| Answers are grounded | Every citation appears verbatim in its chunk; every number in an answer appears in a cited quote; otherwise the answer is not shown |
| Abstain when the contract is silent | Unanswerable questions return "Insufficient evidence" (measured 8/8 in every run) |
| Severity is not a verdict | No overall safety score; High, Medium, and Low labeled as review priority |
| Works offline | All tests pass with no network; extractive mode needs no key |
| Cloud calls need consent | No provider call without `AI_ENABLED=true` or an explicit per-tab Studio consent |
| Keys are never stored | A Studio key lives in tab memory only; never in the database, logs, browser storage, or URLs |
| Hosted demo is safe to publish | Uploads, deletes, indexing, Studio, and cloud AI refused even with override headers or environment variables |
| Honest measurement | A blocked provider is "Not measured", never 0%; unknown cost stays "Unknown" |

## 7. User journeys

1. **First visit:** the onboarding guide and a five-step sample walkthrough show a quoted answer within the first minute, with no setup.
2. **Ask a question:** select a contract, ask, read the quote, expand the citation for page and section, copy the answer, and rate it.
3. **Review a contract:** press Review contract, scan 17 provisions labeled detected, uncertain, or not detected, and click any to see its excerpt.
4. **Prioritize risks:** assess, filter by severity or category, read conflicts that quote both clauses, and see drafting notes kept separate from evidence.
5. **Bring a model (local):** open AI Model Studio, choose a provider, paste a key for this tab, consent, test, activate. Disconnect forgets the key.
6. **Recover from failure:** a provider error arrives as a labeled extractive fallback with the reason and three actions: change provider, test connection, or continue in extractive mode.

## 8. Architecture decisions and trade-offs

| Decision | Trade-off accepted |
| --- | --- |
| FastAPI with Jinja and vanilla JavaScript, no frontend framework | Less component reuse, but one deployable, a strict Content-Security-Policy with no inline code, and nothing to build |
| SQLite, no hosted database | Single-user only; in exchange, no credentials, migrations, or data-hosting story |
| Embeddings in SQLite with exact NumPy cosine similarity, no vector database | Would not scale to millions of chunks; at a few dozen chunks per contract it is exact and simple |
| Section-based chunks instead of fixed windows | Uneven chunk sizes; but unrelated clauses are never merged into one citation |
| Extractive mode as the default | Lower answer quality without a key (measured 12/25 versus 24/25); but the product always works and there is a fair baseline |
| Verification after generation | Some correct model answers are rejected and fall back; a wrong quote is never shown as evidence |
| Read-only hosted mode | The public demo cannot show AI; but it cannot leak data, incur cost, or be abused |
| Vercel native FastAPI | No custom adapter; static files stay in the function so security headers apply to every asset |

The full record is in [DECISIONS.md](DECISIONS.md).

## 9. Retrieval-augmented generation

1. **Ingest:** type, size, and file-signature checks; text extraction with page or paragraph numbers; section-based chunks.
2. **Retrieve:** semantic retrieval with `gemini-embedding-2` (768 dimensions) cached per chunk, or offline lexical retrieval with stemming and a small contract-synonym table. Retrieval never crosses documents.
3. **Generate:** the model answers only from retrieved chunks, as structured JSON with citations.
4. **Verify:** verbatim quotes, numbers backed by quotes, no verdict language, conflicts must cite two operative clauses. Drafting notes and reviewer instructions inside a document are never accepted as evidence.
5. **Degrade:** any failure becomes a labeled extractive answer with the reason. No other provider is tried silently.

Retrieval and generation are configured separately, so OpenRouter can generate over Gemini retrieval or over lexical retrieval.

## 10. Model selection

- **Generation:** `gemini-3.5-flash-lite`, chosen as a current low-cost text model in the December 2026 Gemini documentation. The task is short, grounded extraction, not open-ended reasoning, so a small fast model fits.
- **Embeddings:** `gemini-embedding-2` at 768 dimensions, the smallest recommended size. Fewer dimensions mean less storage and faster cosine search; the measured retrieval hit rate was 100% (17/17) on the original set.
- **Second provider:** OpenRouter in free-only mode (`openrouter/free` and verified `:free` models), to show provider independence at no cost. Any response OpenRouter reports as charged is discarded.
- **Not chosen:** local models and self-hosted embeddings (out of scope by constraint), and additional paid providers.

Prices are not hardcoded, because they change. Cost appears only when the owner enters verified prices.

## 11. Gemini versus extractive evaluation

**Measured** on the original 25-question synthetic dataset (31 December 2026, one live run, approved in advance):

| | Extractive baseline | Gemini semantic RAG |
| --- | --- | --- |
| Cases passed | 12/25 | 24/25 |
| Retrieval hit | 41% (7/17) | 100% (17/17) |
| Answer correctness | 24% (4/17) | 100% (17/17) |
| Citation correctness | 24% (4/17) | 94% (16/17) |
| Abstention | 100% (8/8) | 100% (8/8) |
| Risk precision / recall (merged with rules) | 79% / 83% | 100% / 100% |
| Median latency | about 0 ms | 2,061 ms |

That run made 53 cloud calls with 0 errors, using 19,921 input, 12,580 output, and 433 query-embedding tokens. The paid-tier-equivalent estimate was about $0.0375; the billed cost is unknown because the key is on the free tier.

The single miss is instructive: the model correctly said two termination terms conflict but quoted the sample's own drafting note instead of the Section 7 clause. That led to a rule that conflicts must cite two operative clauses, and drafting notes are never evidence. Replaying the recorded answers through today's verifier passes 17/17.

**Measured, offline, later phases:** after retrieval improvements tuned on a dev split only, the extractive baseline reaches 14/25 on the original set, 13/13 on the Phase 5 dev split, and 11/19 on the Phase 5 held-out split (measured once, then frozen and not rerun).

**Caveats:** one live run is not a rate; the datasets are small and written by the same author as the rules; no lawyer reviewed the results.

## 12. OpenRouter and graceful degradation

The Gemini versus OpenRouter comparison (1 January 2027, five core cases, approved) measured Gemini at 5/5 with a 3,078 ms median. Every OpenRouter request failed: the test network intercepted TLS to `openrouter.ai` and returned "Access Denied".

The product decision was to record OpenRouter as **"Not measured — network restricted"**, not 0%. A connection failure says nothing about model quality, and scoring it would mislead. Certificate verification was never disabled to work around the block.

That failure drove the Phase 5 recovery design: each failure is named (network restriction, TLS interception, outage, rejected key, rate limit, quota) and classified as connection, quality, or policy. The user gets three actions instead of a stack trace. A fallback is always labeled, says why, and states that no other provider was tried.

## 13. Responsible AI

- **Grounding:** quote or abstain; verification before display.
- **No verdicts:** severity is review priority; no overall safety score; no invented clauses, statutes, or scores.
- **Prompt injection:** documents are data. Planted instructions aimed at AI systems are skipped and never quoted as evidence. This reduces, but cannot eliminate, the risk.
- **Privacy:** synthetic documents only; cloud calls need consent; free tiers may log submitted text; keys are never persisted.
- **Honest labeling:** every answer names its source (Semantic RAG, Lexical RAG + cloud generation, Extractive, Extractive fallback, Guardrail). The hosted demo carries a banner saying its answers are not live LLM output.
- **Human oversight:** every screen carries the disclaimer; findings say "Needs human review".

Details: [RESPONSIBLE_AI.md](RESPONSIBLE_AI.md).

## 14. Observability and unit economics

AI Analytics records each cloud call: provider, requested and served model, latency, input and output tokens, fallback cause, and cost. Cost is split three ways (estimated from owner-entered prices, reported by the provider, billed) because they differ, and a missing number reads "Unknown", never $0.

**Measured:** the full live evaluation of 25 questions plus risk extraction cost about $0.0375 at paid-tier-equivalent rates, roughly $0.0015 per question including its share of risk extraction.

**Hypothesis:** cost per contract reviewed is dominated by generation tokens, not embeddings, because document embeddings are computed once and cached. This needs a real usage log to confirm. An illustrative cost framework is in [BUSINESS_CASE.md](BUSINESS_CASE.md).

## 15. UX decisions

- **One page, nine screens, two navigation groups** (Workspace and AI Intelligence), so the AI machinery never crowds the review workflow.
- **Citations collapsed by default** with page and section visible, so answers stay scannable.
- **Three provision labels** instead of two: "Uncertain — requires review" is more honest than forcing a yes or no.
- **Mode label always visible**, so users never wonder whether a model is involved.
- **Onboarding walkthrough** that reaches a quoted answer with no setup.
- **Destructive actions confirmed**, with the consequence stated.
- **Accessibility:** a skip link, keyboard paths to every screen, visible focus, WCAG AA contrast on every badge, and no sideways scrolling at 390 px.

## 16. Browser testing and QA

`scripts/browser_acceptance.py` drives local headless Chrome over the DevTools protocol, using only the Python standard library, a temporary database, and free ports. It covers desktop, mobile, and hosted mode, and regenerates the screenshots.

**Measured:** 89 of 89 checks pass. Earlier runs found and fixed real defects: a double-delete race in the confirmation dialog, a 182 px horizontal overflow on mobile caused by screen-reader-only table text, and four badge colors below WCAG AA contrast.

For the release, `scripts/hosted_bundle_smoke.py` copies only the files Vercel would bundle into a read-only folder and runs the app there with decoy keys that must be ignored: 27 of 27 checks pass, nothing is written, and no database is created.

Automated tests: 186 (95 offline and deterministic, 91 against mocked providers), with no network access.

**Measured, production (1 January 2027):** the deployed demo at [jurisavya-ai.vercel.app](https://jurisavya-ai.vercel.app/) passed read-only smoke tests. Every screen opened, the banner and disclaimer showed, Copilot quoted the governing-law clause with a citation and abstained on an off-topic question, all three samples reviewed, the golden set ran 31 of 31, and the 390 px layout had no sideways scroll. Studio, upload, delete, and index requests returned 403 even with fake key and consent headers. There were no console errors, and API responses matched a local hosted run of the same commit.

## 17. Success metrics and North Star

**North Star (defined, not yet measurable):** the percentage of contract-review tasks that finish with a verified supporting excerpt, counting correct abstentions as successes. The build records the raw events but has no "task complete" control yet, so this cannot be reported as a number.

| Metric type | Metric | Status |
| --- | --- | --- |
| Quality guardrail | Citation correctness on the golden and evaluation sets | Measured |
| Safety guardrail | Abstention on unanswerable questions | Measured, 100% in every run |
| Safety guardrail | Zero uploads and zero cloud calls in the hosted demo | Enforced by tests |
| Reliability | Fallback rate by cause | Instrumented |
| Cost | Cost per answered question | Estimated once; needs real usage |
| Adoption | Questions per session, return visits, feedback ratio | Hypothesis; instrumented locally only |

## 18. Roadmap

**Next:** a held-out set written by someone other than the rule author; human review of a sample of answers; an OpenRouter comparison from an open network; repeated live runs to measure variance; a task-complete control so the North Star becomes measurable.

**Later, each behind an explicit decision:** authentication and roles, durable hosted storage, contract comparison, drafting assistance, verified legal research, OCR.

**Commercial directions** are hypotheses in [ROADMAP.md](ROADMAP.md) and [BUSINESS_CASE.md](BUSINESS_CASE.md).

## 19. Lessons learned

1. **A baseline makes AI value visible.** Without the extractive arm, "24/25" would have no reference point.
2. **Verification beats prompting.** The most reliable quality gains came from checking outputs mechanically, not from rewording prompts.
3. **Measure the failure, not just the model.** A blocked network is not a bad model; recording "Not measured" kept the comparison honest.
4. **Freeze the held-out set early.** After dev-split tuning, the held-out split was no longer a clean estimate, so it is frozen with a hash and a fresh set is on the roadmap.
5. **Documents can carry instructions.** The sample's own drafting note was quoted as evidence once; treating document text as data became a rule.
6. **Shipping safely is a product decision.** The hosted demo's limits (no AI, no uploads) are what make it safe to share publicly.
7. **AI-assisted engineering still needs clear acceptance criteria.** Precise requirements and test-backed definitions of done kept the implementation aligned.

## 20. Limitations

- A portfolio prototype, not a legal product. No claim of legal accuracy, and no real client documents were ever used.
- Evaluation datasets are small, synthetic, and written by the rule author. No human expert review has been recorded.
- One live Gemini run; variance is unknown. OpenRouter quality is unmeasured.
- Lexical retrieval misses many paraphrases; rule-based extraction misses clauses worded far from its patterns.
- Single-user, no authentication, no durable hosted storage.
- No customer research, market sizing, or pricing validation has been done. Every commercial statement is a hypothesis.
