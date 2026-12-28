# Rerunning the experiments

Use the [offline report](../README.md) first. It needs only the Python standard library. The steps below apply to fresh execution on isolated benchmark services. Do not point the runner at production tools. Some experimental policies intentionally return stale values.

## Choose a path

| Command | What runs | External requirements |
| --- | --- | --- |
| `python report.py --json` | Recompute point estimates for §§5.2–5.8 | None |
| `python experiments/intervals.py` | Bootstrap §§5.2, 5.3 and 5.5 | NumPy |
| `python experiments/run.py main --code-only` | Check code, policy and vector hashes for all eight methods | Git and base dependencies |
| `python experiments/run.py stress` | Generate all 84 synthetic tasks and validate task and suite hashes | Git and base dependencies |
| `python experiments/replay.py` | Run 100 scripted branches on a local MCP server and compare decisions with the archive | Git, base dependencies and loopback sockets |
| `python experiments/smoke.py --data private-data` | Execute one reference task from each benchmark using B0 | Installed benchmarks and reconstructed tasks |
| `python experiments/run.py … --run …` | Collect fresh C1 traces | Configured OpenCode provider and the dependencies for the selected workload |

The base environment was tested with Python 3.11. Use a POSIX shell with Git, activate your virtual environment, and run commands from the repository root. Keep the checkout unmodified for reproduction. Do not pass Python's optimization flag, as the historical runtime includes assertions.

## Reconstruct benchmark tasks

1. In the main environment, run `python -m pip install -r requirements-live.txt`. This adds BFCL v4 multi-turn and local retrieval dependencies. The historical experiment machine used Python 3.13 for the core, Python 3.11 for AppWorld and Python 3.12 for τ².
2. Create an isolated environment for [AppWorld](https://github.com/StonyBrookNLP/appworld) and install [the pinned requirements](../runtime/requirements-appworld.txt). Follow the benchmark's setup and data access instructions for data version 0.1.0. The root must contain `data/datasets/{train,dev}.txt`, the tasks with ground-truth API logs, and `data/api_docs/standard`.
3. Install [τ²-Bench v1.0.1](https://github.com/sierra-research/tau2-bench/tree/v1.0.1) in a separate environment. Use the Telecom base split. The checkout root must contain `data/tau2/domains/telecom/{tasks,split_tasks}.json`. The benchmark versions and task IDs are recorded in [the source manifest](../runtime/data/manifest.json).
4. Copy the local configuration template and replace the absolute paths. Leave out API keys. Use the Python binary inside each benchmark's virtual environment. A path to the base interpreter can silently bypass that environment.

```sh
cp runtime/configs/environment.example.json runtime/configs/environment.local.json
# Edit the new file before continuing.
python experiments/prepare.py private-data
python experiments/smoke.py --data private-data
python experiments/run.py main --data private-data
python experiments/run.py ablation --data private-data
python experiments/run.py stability --data private-data
```

The preparer builds in a temporary copy, writes three reconstructed task files and the native telecom pool to a **new** directory, and validates the three manifests. If you already have those files, pass their directory to `--data`. A mismatched hash usually means a dataset or generator changed. Check the source versions before proceeding. Do not regenerate the paper locks to bypass the check. The historical manifest uses `heldout` for the source split. This label does not imply that no variant was used in development.

## C1 model runs

The C1 adapter uses OpenCode 1.19.6 with the provider route `paratera/DeepSeek-V4.1-Flash`. The compatibility name `traex` selects the runner's CLI interface. Set `model_cli` to the absolute path of [flash_c1.py](../runtime/scripts/flash_c1.py). Configure the provider independently in OpenCode. Each invocation isolates OpenCode's data and state directories, so the provider must work outside your interactive session. Set `PARATERA_OPENCODE_BIN` if the binary is outside PATH.

Use local copies of Qwen/Qwen3-Embedding-0.6B and Qwen/Qwen3-Reranker-0.6B for retrieval. Set `HF_HOME` to your model cache before launching. The historical vectors cover a fixed set of strings. A new query can miss that set. The encoder and reranker load local weights only. Server credentials and model API keys do not belong in this repository.

**These commands use provider quota.** Each invocation creates a new private directory. Start with one task. Omitting `--limit` runs the entire selected arm. Fresh model outputs, retries and usage may differ from the recorded observations.

```sh
python experiments/run.py main --arm Ours --data private-data --limit 1 --run local-runs/main-ours-01
python experiments/grade.py main local-runs/main-ours-01 --data private-data
python experiments/run.py ablation --arm NoStateB0 --data private-data --limit 1 --run local-runs/ablation-01
python experiments/grade.py ablation local-runs/ablation-01 --data private-data
python experiments/run.py stress --arm B0 --limit 1 --run local-runs/stress-01
python experiments/grade.py stress local-runs/stress-01
```

The launcher stops at an incomplete attempt. Keep its files. Review missing usage separately from an actual unstructured output, which counts as a failure. New runs have their own protocol fingerprint. The grader checks the suite, runtime, task and policy and uses the archived item denominators. It reads the new result JSON and adjacent event trace. Keep both files together. The historical stability experiment used ten independent repetitions per method and additional manual format review. The launcher runs one repetition of its final 20 cases at a time. The historical stability scores are available in the offline report.

## Method identifiers

| Suite | Identifier | Configuration |
| --- | --- | --- |
| main, ablation, stability, stress | B0 | Uncached, no reuse prompt |
| main | B0-P | Uncached, with reuse prompt |
| main | B1 | OpenAI Agents SDK catalog cache adaptation |
| main | B3 | MCP Gateway tool retrieval adaptation |
| main | B4 | Merchant et al. answer cache adaptation |
| main | B5-Hierarchical | Tool-level Hierarchical Caching adaptation |
| main | Full Static Cache | Fixed reuse policy after call generation |
| main, ablation, stability, stress | Ours | Full client loop for the selected suite |
| ablation | FullCatalog | Full tool catalog with other disclosures retained |
| ablation | NoStateB0 | B0 input construction and the full execution backend |
| ablation | DiscloseOnly | Disable local responses to reads |
| ablation | NoWriteInvalidation | Skip the invalidation of valid reads after successful writes |

The historical identifier NoStateDisclosure in the ablation CSV refers to the **additional diagnostic** that retained the small catalog and withheld read and operation evidence. The figure's No State Disclosure bar uses NoStateB0. The main comparison excluded the FastMCP server-side pilot.

## Scope of the release

The client source and manifest fingerprints are frozen. The portable runner reconstructs each arm in an isolated directory. It does not reproduce the original scheduler's parallel launch order, retry queue, provider caches or machine-specific configuration. The C2–C5 routes, native-task launcher, raw user and model text, and private audits are not bundled. Their public measurements support offline analysis. The 50-pair scripted replay uses a separate warm cache of 104 embeddings for those synthetic inputs. It never changes the 849 vectors used for the main and ablation preflights.
