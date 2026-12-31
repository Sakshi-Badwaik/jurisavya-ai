# Evaluation

Every score below was produced by a command in this workspace. None is estimated. There are three separate suites. They are never mixed.

| Suite | Command | Network | Runs on dashboard refresh |
| --- | --- | --- | --- |
| Deterministic golden set | `python -m evaluation.evaluation_runner` | None | Only when "Run evaluation" is pressed |
| Mocked cloud and security tests | `python -m pytest` | None. The gateway is faked or stubbed. | No |
| Live comparison | `python -m evaluation.live_evaluation --live --subset core\|full` | Gemini | Never. The dashboard only reads the saved file. |

Without `--live`, the live script runs the extractive arm only, makes no network call, and writes no file.

## Deterministic golden set (extractive)

- Cases: 31 run, 31 passed
- Retrieval hit rate, answer correctness, citation correctness, abstention, risk precision, and risk recall: 100% each
- LLM faithfulness: not measured. This suite does not call a model.
- Pytest: 44 passed. That covers 13 original tests, 19 mocked cloud tests, and 12 security tests.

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

## How the metrics are computed

- **Retrieval hit:** at least one gold sentence appears in a retrieved chunk (live) or a quoted sentence (extractive).
- **Answer correctness:** every expected fact, or one of its accepted spellings, appears in the answer.
- **Citation correctness:** every citation is verbatim in its chunk, and at least one citation contains a gold sentence.
- **Faithfulness:** an automated check, not a human judgment. Citations must be verbatim, no banned phrase may appear (for example "legally safe"), and any number in the answer must appear in a cited excerpt.
- **Abstention:** unanswerable cases return the exact abstention sentence or the guardrail.
- **Risk precision and recall:** compared with required categories per contract. Optional categories are ignored on both sides.

## Limits

- The datasets are small, synthetic, and written by the same author as the rules and prompts.
- Faithfulness has not been rated by a human lawyer.
- One provider outage (503 UNAVAILABLE) was seen during manual contract review of the employment agreement. It fell back to rules and was labeled `rule_based_fallback`.
- The live script stops after two consecutive rate-limit fallbacks and marks the remaining cases `not_run` rather than passed.
