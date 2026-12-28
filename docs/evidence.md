# Evidence and interpretation

The files in [evidence](../evidence/) contain measurements and task identifiers. Original prompts, provider credentials, private environment files, model transcripts and raw tool payloads are excluded. The synthetic state-pair fixture contains only simulator accounts. The numeric vector files use hashed text keys. No third-party benchmark corpus or model weights are bundled.

## What the report computes

| Paper section | Inputs | Unit |
| --- | --- | --- |
| Motivation and §5.4 | [catalog](../evidence/catalog.csv), [read events by case](../evidence/reads.csv), [rechecks](../evidence/checks.csv) | 294 cases per method and 29 explicit recheck turns per method |
| §5.2 | [main](../evidence/main.csv) | 8 methods × 294 cases |
| §5.3 | [ablation](../evidence/ablation.csv), [disclosure audit](../evidence/disclosure.csv), [invalidation audit](../evidence/invalidation.csv) | 6 configurations × 96 cases, plus one diagnostic configuration |
| §5.5 | [generalization](../evidence/generalization.csv) | 5 settings × 3 methods × the same 30 cases |
| §5.6 | [stability](../evidence/stability.csv), [state pairs](../evidence/state.csv) | 10 repeats of 20 cases per method and 50 paired scenarios per method |
| §5.7 | [stress](../evidence/stress.csv), [latency](../evidence/latency.csv) | 84 unique cases per method and 3 trace replays per latency level per method |
| §5.8 | [task identities](../evidence/original_ids.csv), [unaugmented tasks](../evidence/original.csv) | 3 overlapping cohorts of 30 tasks per method |

The report sums input and output tokens over attempts. Cached inputs count as input and reasoning counts as output. It excludes local embedding work. Remote requests include catalog lookups, authentication, tools and retries with a successful HTTP status and parseable response. Evaluation controls do not count. The primary cost measures are proxies for work, not monetary bills.

Main and generalization savings equal 100 × (1 − Ours / comparison) using aggregate cost. Ablation changes equal 100 × (variant / Ours − 1). Accuracy differences follow the same numerator order in percentage points. The [bootstrap](../experiments/intervals.py) resamples original tasks within each dataset, keeping variants and methods paired. It uses 10,000 draws, seed 20261116, and the 2.5th and 97.5th percentiles.

## Scoring and samples

- We excluded all six variants of BFCL tasks 177 and 181 before the main comparison because required ticket identifiers and owners were missing. The remaining 294 variants come from 18 AppWorld, 33 BFCL and 47 τ² tasks. Development checks used 124 of the 294 cases. The full panel is not an untouched test set.
- Accuracy is the fraction of correct items pooled across cases. Where no separate answer item exists, task success contributes one binary item (23 main cases). A missing structured answer receives zero credit while retaining the cost. We expanded equivalence rules after inspecting responses and applied them across methods. Two music tasks account for 74 of the 80 additional credits for Ours. This review changed the ranking against B0. Item accuracy alone does not establish better model capability or correct writes.
- The main and ablation scorers operate on result files and adjacent event streams. The public counters support recomputation of aggregates. Independent regrading of the original answers would require the private traces. The state-pair replay is independently runnable.
- The 96 ablation cases represent 29 original tasks. B0 reuses 41 matching main runs. The full ablation system has its own 96 runs. One interrupted tool call accounts for 93 of the 94 items separating Ours and DiscloseOnly. Without post-write invalidation, 24 stale reads occurred in 9 cases. The broader audit found 52 stale references and 13 cases with a stale read or reference. These are separate quantities.
- The read audit records the offline classification for each case. A repeated key alone is insufficient. The audit checks permission scope, freshness, dependency versions, recheck instructions, successful prior observations and agreement with the server. For explicit rechecks we count turns with a successful remote read through the designated tool. Using any read in the turn gives a different measure.
- Generalization retains each harness's own usage reporting. C1 reuses matching main records. C3 belongs to both comparisons and is counted once. On C5, Ours sent 9.9% more remote requests than Full Static Cache, and the item accuracy difference came from one case.
- Stability averages the per-run savings over ten runs. The 20-case panel was revised after inspection. One case repeated identical follow-ups and another had contradictory file-state requirements. The latter replacement was run ten times per method. The other 19 records per run were retained. The diagnostic retry of case 16 is excluded and its original failure remains. Historical playlist grading included manual layout review.
- The state test varies explicit rechecks, freshness, authorization, and write scope. One branch requires correct local reuse. The other requires a correct remote response or an appropriate refusal. Both must pass. Thirteen pairs straddle the system's own freshness thresholds. Dropping them yields 29/37 for Ours and 10/37 for Full Static Cache.
- Three stress sweeps share the same center (80 tools, 40% repeated targets, five turns) in each domain. They add unrelated tools. The latency sweep excludes model generation time.
- The initial unaugmented cohort includes incomplete runs. The paired-complete analysis retained 23 tasks and added seven qualifying tasks from eleven additional candidates. After inspecting scores, the post hoc analysis replaced BFCL case 09, passed only by B0, with case 11. These analyses overlap. Use the initial cohort for the primary comparison. All three paired cost intervals include zero. Pass rates use the datasets' native checks.
