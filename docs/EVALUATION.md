# Evaluation

Every score below was produced by a command in this workspace. None is estimated. There are three separate suites. They are never mixed.

| Suite | Command | Network | Runs on dashboard refresh |
| --- | --- | --- | --- |
| Deterministic golden set | `python -m evaluation.evaluation_runner` | None | Only when "Run evaluation" is pressed |
| Mocked cloud and security tests | `python -m pytest` | None. The gateway is faked or stubbed. | No |
| Live comparison | `python -m evaluation.live_evaluation --live --subset core\|full` | Gemini | Never. The dashboard only reads the saved file. |
| Provider comparison | `python -m evaluation.provider_comparison --live` | Gemini and OpenRouter | Never. Run once on 2027-01-01, with approval. |
| Recorded-output replay | `python -m evaluation.replay_recorded` | None | No |

Without `--live`, the live script runs the extractive arm only, makes no network call, and writes no file. The provider comparison without `--live` prints its plan and the embedding-cache status, and writes no result file.

## Deterministic golden set (extractive)

- Cases: 31 run, 31 passed
- Retrieval hit rate, answer correctness, citation correctness, abstention, risk precision, and risk recall: 100% each
- LLM faithfulness: not measured. This suite does not call a model.
- Pytest: 113 passed. That covers:
  - 13 original tests
  - 19 mocked Gemini tests
  - 12 security tests
  - 47 mocked OpenRouter and AI Model Studio tests
  - 19 release checks: the four operating modes, disconnect, index reuse, conflicting clauses, and missing-clause wording
  - 3 mocked provider-comparison tests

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
| Passed (provider's own answers) | 5/5 | 0/5 (not measured, see below) |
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

The 0/5 is a connectivity failure, not a measure of model quality.

## How the metrics are computed

- **Retrieval hit:** at least one gold sentence appears in a retrieved chunk (live) or a quoted sentence (extractive).
- **Answer correctness:** every expected fact, or one of its accepted spellings, appears in the answer.
- **Citation correctness:** every citation is verbatim in its chunk, and at least one citation contains a gold sentence.
- **Faithfulness:** an automated check, not a human judgment. Citations must be verbatim, no banned phrase may appear (for example "legally safe"), and any number in the answer must appear in a cited excerpt.
- **Abstention:** unanswerable cases return the exact abstention sentence or the guardrail.
- **Risk precision and recall:** compared with required categories per contract. Optional categories are ignored on both sides.

## Limits

- The datasets are small, synthetic, and written by the same author as the rules and prompts.
- The held-out contracts informed the Phase 4B absence wording, so they no longer serve as an unseen test of the rules.
- Five cases per provider is a smoke comparison, not a ranking. `openrouter/free` may route each request to a different model.
- Faithfulness has not been rated by a human lawyer.
- One provider outage (503 UNAVAILABLE) was seen during manual contract review of the employment agreement. It fell back to rules and was labeled `rule_based_fallback`.
- The live script stops after two consecutive rate-limit fallbacks and marks the remaining cases `not_run` rather than passed.
