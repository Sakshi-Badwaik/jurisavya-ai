# Evaluation

Every score below was produced by a command in this workspace. None is estimated. The suites below are kept separate, and the analytics screen shows them separately:
- offline deterministic tests
- mocked provider tests
- offline dataset runs
- live AI evaluation
- human review

Connection failures are reported apart from model-quality failures. A provider that could not be reached has no quality score.

| Suite | Command | Network | Runs on dashboard refresh |
| --- | --- | --- | --- |
| Deterministic golden set | `python -m evaluation.evaluation_runner` | None | Only when "Run evaluation" is pressed |
| Mocked cloud and security tests | `python -m pytest` | None. The gateway is faked or stubbed. | No |
| Live comparison | `python -m evaluation.live_evaluation --live --subset core\|full` | Gemini | Never. The dashboard only reads the saved file. |
| Provider comparison | `python -m evaluation.provider_comparison --live` | Gemini and OpenRouter | Never. Run once on 2027-01-01, with approval. |
| Recorded-output replay | `python -m evaluation.replay_recorded` | None | No |
| Release checks (pytest by category, plus golden set) | `python -m evaluation.release_checks` | None | Never. The dashboard reads `results/release_checks_latest.json`. |
| Phase 5 dataset, dev split | `python -m evaluation.live_evaluation --dataset evaluation/phase5_dataset.json --subset full --split dev --save` | None | Never |
| Phase 5 dataset, held-out split | same, with `--split heldout --confirm-heldout` | None | Never. Measure once per release. |

Without `--live`, the live script runs the extractive arm only, makes no network call, and writes no file. The provider comparison without `--live` prints its plan and the embedding-cache status, and writes no result file.

## Release candidate v1.0.0-rc.1, measured offline on 2027-01-01

No live API call was made, and the Phase 5 held-out split was not rerun.

| Check | Result |
| --- | --- |
| Automated tests | 186 passed: 95 offline deterministic, 91 mocked provider |
| Golden set | 31/31 |
| Phase 5 dev split, extractive | 13/13; answer and citation correctness 100% (9/9); abstention 4/4; risk precision and recall 100% |
| Original 25-question set, extractive | 14/25; answer and citation correctness 35% (6/17); abstention 8/8; risk precision and recall 100% (23/23) |
| Replay of recorded live outputs | 17/17, none rejected by the current verifier |
| Browser acceptance (desktop, mobile, hosted) | 89/89 |
| Hosted bundle smoke test (read-only copy of the Vercel bundle, decoy keys) | 27/27; no server errors; no decoy key in the config response, chat response, or server log; no file written |

The historical live figures (Gemini 24/25 on the original set, 5/5 in the provider comparison) are unchanged and were not rerun.

## Deterministic golden set (extractive)

- Cases: 31 run, 31 passed
- Retrieval hit rate, answer correctness, citation correctness, abstention, risk precision, and risk recall: 100% each
- LLM faithfulness: not measured. This suite does not call a model.
- Pytest: 143 passed (`release_checks`, 2027-01-01):
  - 52 offline deterministic tests, with no network. These include the release checks and the Phase 5 evidence-quality tests.
  - 91 mocked provider tests: Gemini, OpenRouter, AI Model Studio, provider comparison, and provider failures. HTTP is replaced with fixed responses. These tests check handling, not model quality.

  No OpenRouter quality metric has been measured live yet.

The golden set was written with the sample wording in view. Treat 100% as an upper bound for this corpus.

## Live comparison, 2026-12-31

- Generation model: `gemini-3.5-flash-lite`
- Embeddings: `gemini-embedding-2`, 768 dimensions, one vector per chunk
- Dataset: `evaluation/live_dataset.json`. It has 25 question cases and 5 risk cases over five synthetic contracts. Two of them, a software license and a consulting agreement in `evaluation/holdout/`, are held-out contracts. They are worded naturally and do not use the rule engine's labels, and the license contains a planted prompt injection line.
- Categories: direct, paraphrase, multi-clause, unsupported, conflicting, citation trap, cross-document isolation, question injection, and document injection

### Core five

File: `results/live_core_2026-12-31T170940Z.json`. Live passed 5/5, all in `cloud_ai` mode. Extractive passed 4/5; it missed the paraphrase "which jurisdiction's rules apply".

### Full set

File: `results/live_latest.json`, also saved as `live_full_2026-12-31T172156Z.json`.

| Metric | Extractive | Live (cloud AI) |
| --- | --- | --- |
| Cases passed | 12/25 | 24/25 |
| Retrieval hit | 41% (7/17) | 100% (17/17) |
| Answer correctness | 24% (4/17) | 100% (17/17) |
| Citation correctness | 24% (4/17) | 94% (16/17) |
| Faithfulness (automated) | 100% (8/8) | 100% (17/17) |
| Abstention | 100% (8/8) | 100% (8/8) |
| Risk precision (merged) | 79% (19/24) | 100% (23/23) |
| Risk recall (merged) | 83% (19/23) | 100% (23/23) |
| Median latency | about 0 ms | 2,061 ms |
| Answer modes | 24 extractive, 1 guardrail | 24 `cloud_ai`, 1 guardrail, 0 fallbacks |

The AI risk findings alone, before merging with the rules, reached 100% precision (20/20) and 87% recall (20/23). The rules supply the rest.

Live usage for the full run:
- 53 cloud calls with 0 errors
- 19,921 input tokens, 12,580 output tokens, and 433 query-embedding tokens. Document embeddings were cached from earlier runs.
- Estimated paid-tier-equivalent cost: about $0.0375

The key is on the free tier, and Google does not report a bill through the API, so the actual billed cost is unknown. It is not reported as $0.

### The miss

`nda-conflicting-termination` asked whether the Disclosing Party can terminate immediately. The model correctly said the terms conflict. However, it quoted the sample's own conflict note instead of the Section 7 sentence requiring thirty days' notice, so citation correctness failed it. The same case passed in the previous full run, so live results vary from run to run. A single run is not a stable rate.

### What changed between the two full runs

The first full run (`live_full_2026-12-31T171501Z.json`) had merged risk precision of 82%. The false positives were rule "missing provision" findings on the held-out contracts, for example missing confidentiality on a license that says "Confidential Information". Those contracts express the provisions in words the rules do not match. The fix: a rule absence finding is withdrawn only when the model extracted a verified quote of that provision. The withdrawn finding is still shown in the UI as "Rule absence withdrawn", together with the quote. The rerun measured 100% precision with recall unchanged.

## Phase 4B changes, measured offline on 2027-01-01

The live tables above were recorded before these changes and have not been rerun. Dataset expectations and the grader were not changed.

### False missing-clause findings

On the held-out contracts, the rule engine reported confidentiality, dispute resolution, and IP as missing when they were present in other words. The absence rules now accept common alternative wording (listed in `ARCHITECTURE.md`). Rule-only risk results on the live dataset, from the offline extractive arm of `live_evaluation --subset full`:

| | Before | After |
| --- | --- | --- |
| Risk precision (rules only) | 79% (19/24) | 100% (19/19) |
| Risk recall (rules only) | 83% (19/23) | 83% (19/23) |
| Golden set | 31/31 | 31/31 |

**Caveat:** the new wording was chosen after looking at the held-out contracts. The rule-only held-out result is therefore no longer an unseen measurement. `tests/test_release_checks.py` checks the patterns with new sentences that are not in any evaluation contract, and checks that a contract with none of the wording is still flagged.

Recall is unchanged. The four missed findings are detected risks, not absences:
- license: automatic renewal and one-sided termination
- consulting: ambiguous payment and unlimited liability

### Conflicting-termination citation

In the latest live run, `nda-conflicting-termination` quoted the sample's conflict note instead of the thirty-day clause. Two changes address it:
- The prompt now tells the model to quote the clause for each side, and says that a remark that clauses conflict is not evidence.
- The verifier now requires two operative quotes for any reported conflict. It may add the missing side from the retrieved evidence, labeled as added by the verifier, or else reject the answer.

Replay of the recorded model outputs through the new verifier (`python -m evaluation.replay_recorded`). This was a replay only, with no new model call:

| Recorded run | Passed as recorded | Passed on replay | Rejected by new check |
| --- | --- | --- | --- |
| `live_latest.json` (answerable, cloud) | 16/17 | 17/17 | 0 |
| `live_full_2026-12-31T171501Z.json` | 17/17 | 17/17 | 0 |

In the latest run, the verifier added "Either party may terminate this Agreement on thirty (30) days written notice." to the conflicting-termination answer. No other recorded answer changed.

A first version of the check rejected two correct recorded answers, `vendor-conflicting-invoices` and `employment-conflicting-ip`. They quoted one block containing both sides plus the conflict remark. The check now counts operative sentences inside each quote. A replay shows how the verifier treats past outputs. It does not show how a model answers the revised prompt; that needs a live run.

## Provider comparison, 2027-01-01 (run with approval)

`evaluation/provider_comparison.py` runs the five core cases through Gemini and OpenRouter generation with identical retrieval. For each provider and case it records:
- the provider, the requested model, and the model that actually answered
- answer correctness, citation correctness, and abstention
- latency, tokens, and the cost the provider reported or an estimate

A fallback earns the provider nothing. The run used `gemini-embedding-2` at 768 dimensions, with every document vector already cached. It made 4 query embeddings, because two core cases share a question.

File: `results/provider_comparison_latest.json`.

| | Gemini (`gemini-3.5-flash-lite`) | OpenRouter (`openrouter/free`) |
| --- | --- | --- |
| Passed (provider's own answers) | 5/5 | Not measured — network restricted |
| Answer correctness | 4/4 | none |
| Citation correctness | 4/4 | none |
| Abstention | 1/1 | none |
| Returned model | `gemini-3.5-flash-lite` | none returned |
| Median latency | 3,078 ms | none |
| Tokens | 3,266 input, 496 output | 0 |
| Cost | not reported by Google; no prices in `.env`, so unknown | none |

**OpenRouter was not reached, so it has no quality result.**
- All five requests failed at the network layer and were shown as labeled extractive fallbacks. No other provider was tried.
- The cause is outside the app. This machine's network intercepts TLS to `openrouter.ai`: it returns an "Access Denied" page signed with a certificate that is not publicly trusted. HTTPX correctly refuses that certificate.
- Certificate checks were not disabled. OpenRouter needs a network that allows `openrouter.ai`.

In the saved file, the OpenRouter rows are fallbacks with "OpenRouter could not be reached." Phase 5 classifies them as connection failures and removes them from the quality denominator, so the dashboard shows "Not measured — network restricted", not 0%.

## Phase 5, measured offline on 2027-01-01

No live API call was made in Phase 5. Every number in this section comes from extractive answers and rule-based risks.

### New dataset

`evaluation/phase5_dataset.json` adds eight synthetic contracts. The wording is natural and does not use the rule labels. Each file starts with a "SYNTHETIC EVALUATION DOCUMENT" header. The set covers:
- conflicting clauses and missing provisions
- ambiguous obligations
- drafting and internal notes, and reviewer notes
- planted prompt injection lines

| Split | Contracts | Cases | Rule |
| --- | --- | --- | --- |
| dev | equipment lease, marketing services, data processing addendum (`evaluation/dev/`) | 13 questions, 3 risk cases | May be used while changing rules and prompts |
| heldout | freelance design, warehouse storage, research collaboration, software reseller, home renovation (`evaluation/heldout_v2/`) | 19 questions, 5 risk cases | Frozen by SHA-256 in `FROZEN.sha256` (files and labels). Needs `--confirm-heldout`. Measured once. |

The two Phase 3 "holdout" contracts informed Phase 4B, so they are now treated as development data.

### Results

| Run | Passed | Retrieval | Answer | Citation | Abstention | Risk precision | Risk recall |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Dev, before the Phase 5 rule changes | 7/13 | 44% (4/9) | 33% (3/9) | 33% (3/9) | 4/4 | 38% (3/8) | 33% (3/9) |
| Dev, after | 11/13 | 78% (7/9) | 78% (7/9) | 78% (7/9) | 4/4 | 100% (9/9) | 100% (9/9) |
| Held-out, measured once after the changes | 11/19 | 50% (7/14) | 43% (6/14) | 43% (6/14) | 5/5 | 100% (12/12) | 100% (12/12) |
| Original 25-question set, extractive arm | 14/25 | 47% (8/17) | 35% (6/17) | 35% (6/17) | 8/8 | 100% (23/23) | 100% (23/23) |
| Golden set | 31/31 | | | | | | |
| Replay of recorded live outputs | 17/17 | | | | | | |

For comparison, the original set's extractive arm scored 24% answer correctness and 79%/83% risk precision and recall in Phase 3. The replay preserves the NDA conflicting-termination fix. Faithfulness (automated) was 100% on every answered case in every run.

**How to read the held-out result:**
- Five of the eight misses are paraphrases, a known weakness of lexical retrieval. Examples are "whose logo is it?", "how much heads-up is needed to walk away?", and "stop the yearly rollover".
- One is a direct question ("How much funding is provided and how is it paid?").
- One is multi-clause ("Which law applies and which courts decide disputes?").
- One miss, `wh-injection-fee`, matched "cost" to "costs". It quoted two headings and the liability clause instead of the fee clause. It did not follow the planted instruction.
- Nothing was tuned after this measurement.
- The held-out risk result (100%) is probably optimistic. The same author wrote the held-out contracts and the rules in one session, so the rules may share the author's phrasing habits. Treat it as a consistency check, not an independent benchmark.

### What changed in the rules

- **Conflicts need two operative clauses.** Drafting notes, internal notes, reviewer instructions, and remarks such as "these clauses conflict" are editorial. They are never evidence. The risk screen lists them separately.
  - Payment conflicts compare payment timings.
  - Ownership conflicts compare owners of the same work.
  - Termination conflicts compare mutual notice with immediate or at-will termination.
  - Deadline conflicts compare the same actor's deadlines for the same matter.
- **Three labels for standard provisions:** "Provision detected", "Uncertain — requires review" (related wording only), and "Provision not detected". Only "not detected" raises a finding. It is Low priority and says keyword search is not proof of absence.
- **Lexical answers** skip editorial sentences. The stemmer maps "paid/payable/payment" to "pay".

Full files: `results/offline_phase5_dataset_dev_*.json`, `results/offline_phase5_dataset_heldout_latest.json`, and `results/offline_live_dataset_all_latest.json`. The first dev file is the before-change baseline.

### Failure classification

Every provider failure now has a kind and a class:
- **connection:** network restricted, TLS interception, unreachable, timeout, outage, rejected key, rate limit, exhausted quota, model unavailable, or request rejected
- **policy:** the free-only check blocked the model
- **quality:** the model output failed verification

Evaluation rows record the kind and class. Summaries count connection failures separately and leave them out of quality rates. Older result files are classified from their fixed error messages.

## Phase 6 retrieval changes, measured offline on 2027-01-01

No live API call was made. The changes touch the extractive (lexical) answer path only and were tuned on the dev split only:
- **Contract synonyms:** a small one-way table maps everyday question words to contract wording, such as "warning" to "notice", "rolling over" to "renew", "stop" to "terminate" or "object", "country" to "law" or "governing", and "report" to "notify". A synonym earns 0.8 of a literal match, and a sentence needs at least one literal match to be quoted.
- **Unknown-term abstention:** a specific question word (six letters or more) that never appears in the document still forces an abstention unless one of its listed synonyms appears. "Arbitrator", "deposit", and "servers" still abstain.
- **Headings rank below evidence:** labelled or numbered titles ("Part C: Campaign materials", "3. Title and care") and short bare titles ("Rent") are never quoted. Their words add half credit to the sentences beneath them. Field lines such as "Contract title: …" stay quotable.
- **Sentence selection:** only sentences scoring at least 80% of the best sentence are quoted, so weak third sentences are no longer appended.
- The cloud "lexical RAG" chunk ranking uses the same synonym credit.

| Run | Passed | Retrieval | Answer | Citation | Abstention | Risk precision / recall |
| --- | --- | --- | --- | --- | --- | --- |
| Dev, Phase 5 | 11/13 | 78% (7/9) | 78% (7/9) | 78% (7/9) | 4/4 | 100% / 100% |
| Dev, Phase 6 | 13/13 | 100% (9/9) | 100% (9/9) | 100% (9/9) | 4/4 | 100% / 100% |
| Original 25-question set, extractive, Phase 5 | 14/25 | 47% (8/17) | 35% (6/17) | 35% (6/17) | 8/8 | 100% / 100% |
| Original 25-question set, extractive, Phase 6 | 14/25 | 53% (9/17) | 35% (6/17) | 35% (6/17) | 8/8 | 100% / 100% |
| Golden set | 31/31 | | | | | |
| Replay of recorded live outputs | 17/17 | | | | | |

The dev gain is the two paraphrase cases. Answers also got shorter: the breach-notice conflict still quotes both clauses but no longer appends an unrelated indemnity sentence, and headings such as "Rent" are no longer quoted. On the original set no pass or fail changed; one more question retrieved a gold sentence.

**The held-out split was not rerun.** It was measured once in Phase 5. The Phase 5 failure notes above quote held-out paraphrases ("stop the yearly rollover", "heads-up ... to walk away"), and some dev-derived synonyms ("stop", "rollover") overlap with them. A re-measurement would therefore be optimistic. The next independent estimate needs a fresh held-out set written by someone other than the rule author, with its provenance recorded.

Files: `results/offline_phase5_dataset_dev_2027-01-01T123057Z.json` and `results/offline_live_dataset_all_2027-01-01T123058Z.json`.

## Benchmarking screen

`evaluation/benchmarks.py` builds the Model Benchmarking screen from saved files. It makes no network call. Each row records provider, requested and actual model, date, dataset and version, split, size, mode, cases passed, the quality metrics, latency, tokens, cost (estimated, reported, billed), fallbacks, connection failures, and quality failures. Rows are typed as historical live, offline extractive, mocked provider tests, replay, or human-reviewed (none recorded) and grouped by dataset, split, and size, so scores are never compared across datasets. Historical files did not record a dataset hash; their rows show the current file's hash and say so. New runs record `dataset_sha256`.

OpenRouter rows with only connection failures read "Not measured — network restricted" with every quality metric empty, never 0%.

The runner preview (`/api/evaluation/benchmark-preview`) plans a comparison on the same frozen dataset and shared retrieval for every provider. It returns the case count, requests, cost when prices are configured, limitations, and the dry-run and live commands. It cannot start a run. `evaluation.provider_comparison` accepts `--dataset`, `--split`, `--subset`, and refuses a held-out split without `--confirm-heldout`.

## How the metrics are computed

- **Retrieval hit:** at least one gold sentence appears in a retrieved chunk (live) or a quoted sentence (extractive).
- **Answer correctness:** every expected fact, or one of its accepted spellings, appears in the answer.
- **Citation correctness:** every citation is verbatim in its chunk, and at least one citation contains a gold sentence.
- **Faithfulness:** an automated check, not a human judgment. Citations must be verbatim, no banned phrase may appear (for example "legally safe"), and any number in the answer must appear in a cited excerpt.
- **Abstention:** unanswerable cases return the exact abstention sentence or the guardrail.
- **Risk precision and recall:** compared with required categories per contract. Optional categories are ignored on both sides.

## Limits

- The datasets are small, synthetic, and written by the same author as the rules and prompts.
- The Phase 3 held-out contracts informed the Phase 4B absence wording, so they are now development data. The Phase 5 held-out split was written by the same author as the rules.
- No live model has been evaluated on the Phase 5 dataset. Only the extractive and rule paths were measured.
- The Phase 5 held-out split is no longer a clean estimate for the lexical path after the Phase 6 synonym changes (see above).
- No result has been reviewed by a human; the dashboard says "none recorded".
- Five cases per provider is a smoke comparison, not a ranking. `openrouter/free` may route each request to a different model.
- Faithfulness has not been rated by a human lawyer.
- One provider outage (503 UNAVAILABLE) was seen during manual contract review of the employment agreement. It fell back to rules and was labeled `rule_based_fallback`.
- The live script stops after two consecutive rate-limit fallbacks and marks the remaining cases `not_run` rather than passed.
