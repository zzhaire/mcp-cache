# MCP-Cache

MCP-Cache uses client-side task state to reduce inference tokens and remote MCP requests. Before the model decides, the client selects tools and prior evidence. After a tool call, it checks whether it can answer locally. A write can invalidate earlier reads. The model and remote server stay unchanged.

This repository contains the experimental implementation, the evaluation scripts, and the counters behind the paper. It is a research system for isolated benchmark environments. In particular, a session check can miss a silent revocation later in the same turn.

## Reproduce the results

From the repository root, these commands require only Python 3.11 or later. They read local counters, verify file integrity, and make no model calls.

```sh
python3 report.py
python3 report.py --json > results.json
python3 -m unittest discover -s tests
```

The main experiment covers three variants of each of 98 tasks from AppWorld, BFCL and the Telecom domain of τ²-Bench. The table shows totals across 294 cases. Accuracy pools individual scored items after supplementary review.

| Method | Input + output tokens | Remote requests | Correct items | Accuracy |
| --- | ---: | ---: | ---: | ---: |
| B0 (no cache) | 67,731,362 | 10,263 | 3,559 / 3,607 | 98.67% |
| Full Static Cache | 68,394,985 | 7,667 | 3,496 / 3,607 | 96.92% |
| MCP-Cache (Ours) | 48,759,109 | 7,282 | 3,583 / 3,607 | 99.33% |

Relative to B0, MCP-Cache used **28.01% fewer tokens** and sent **29.05% fewer remote requests** on the augmented workload. The effect depended on reuse opportunities. Across the initial 30 unaugmented tasks, token usage fell by 1.45% and remote requests increased by 15.46%. See [evaluation details](docs/evidence.md) for sample overlap, scoring, confidence intervals, and post hoc analyses.

The ablation report labels the paper's No State Disclosure configuration as such. It uses the same model input as B0 and keeps the execution backend. The extra compact-catalog control uses a different input. See the [method identifiers](docs/rerun.md#method-identifiers) for the original CSV and JSON keys.

## Run a local experiment

Use a POSIX environment with Git and Python 3.11. The following commands require no API key, benchmark downloads or model weights. The replay starts a local MCP server and supplies scripted calls in place of model inference.

```sh
python3.11 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python experiments/run.py main --code-only
python experiments/run.py ablation --code-only
python experiments/run.py stress
python experiments/intervals.py > intervals.csv
python experiments/replay.py --arm Ours
python experiments/replay.py --arm 'Full Static Cache'
```

The replay checks both branches of each pair against the recorded decisions. Expect **42/50** pairs for Ours and **10/50** for Full Static Cache. Use `--pairs 1` to exercise one pair. A faithful replay can include failed pairs. A mismatch with the archived branch outcomes raises an error.

For fresh model inference, see the [rerun guide](docs/rerun.md). Only the explicit `--run` option in the experiment launcher enables paid inference. Generalization across external providers and the unaugmented-task experiments are available for offline analysis only.

## Code map

| Component | Entry point |
| --- | --- |
| Interaction loop and model accounting | [runner](runtime/exp_core/runner.py), [usage](runtime/exp_core/model.py) |
| Tool selection and state disclosure | [catalog](runtime/ours/catalog_render.py), [read evidence](runtime/ours/intent_cache.py), [operation hints](runtime/ours/publication.py) |
| Interception and state updates | [access](runtime/exp_core/access.py), [scheduler](runtime/exp_core/scheduler.py) |
| Baselines and benchmark variants | [adapters](runtime/related_work/), [task construction](runtime/data/recon/) |
| Exact runtime selection | [launcher](experiments/run.py), [policies](experiments/runtime.py), [locks](experiments/lock.json) |
| Evaluation | [item scoring](experiments/grade.py), [bootstrap](experiments/intervals.py), [offline report](report.py) |

The runtime tree preserves the original code fingerprint, which covers every Python module in four packages, including inactive helpers. One snapshot and four small patches reconstruct all five source versions. The launcher applies patches in temporary directories. Use the commands above for the paper settings. Older profiles in the frozen runtime have different defaults.
