# MCP-Cache

[English manuscript](https://github.com/zzhaire/mcp-cache/blob/paper-en/full.pdf) · [中文稿](https://github.com/zzhaire/mcp-cache/blob/paper-zh/full.pdf) · [Experiments](https://github.com/zzhaire/mcp-cache/tree/experiment) · [Reproduction guide](https://github.com/zzhaire/mcp-cache/blob/experiment/docs/rerun.md)

MCP-Cache is a client-side research system for language agents that use remote tools through the Model Context Protocol (MCP). It reduces model input and repeated remote requests without changing the model or the MCP server.

## How it works

Consider a shopper who asks for a price the assistant has already retrieved. The assistant can show the previous quote to the model before it decides what to do. If the model still requests the price, the client can serve an eligible result locally. A request for a fresh price requires another check.

![MCP-Cache interaction loop with state disclosure, request interception, and state updates](assets/loop.png)

1. **State disclosure.** The client selects relevant tool definitions, previous results and operation notes for the next model decision.
2. **Request interception.** The client checks read eligibility against the full cache. For writes, it distinguishes internal retries from new operations using the operation log.
3. **State update.** After each call, the client records the outcome and invalidates reads that depend on changed resources.

## Main results

The main experiment used OpenCode and DeepSeek-V4.1-Flash on 294 augmented cases derived from 98 tasks across AppWorld, BFCL and τ²-Bench Telecom. Counts below are totals. Accuracy is measured over 3,607 scored items.

| Method | Input + output tokens | Remote requests | Item accuracy |
| --- | ---: | ---: | ---: |
| No cache (B0) | 67,731,362 | 10,263 | 98.67% |
| Full Static Cache | 68,394,985 | 7,667 | 96.92% |
| MCP-Cache | 48,759,109 | 7,282 | 99.33% |

On this workload, MCP-Cache used **28.01% fewer tokens** and sent **29.05% fewer remote requests** than B0. Savings vary with the workload and model. The client can miss changes that the server does not report, including a session revocation within a turn. See [measurement definitions, sample selection and limitations](https://github.com/zzhaire/mcp-cache/blob/experiment/docs/evidence.md).

## Repository guide

| Branch | Contents |
| --- | --- |
| [main](https://github.com/zzhaire/mcp-cache/tree/main) | Project overview and links |
| [experiment](https://github.com/zzhaire/mcp-cache/tree/experiment) | Runtime, baselines, evaluation scripts, archived counters and tests |
| [paper-zh](https://github.com/zzhaire/mcp-cache/tree/paper-zh) | 中文稿、LaTeX 源码、图表和 PDF |
| [paper-en](https://github.com/zzhaire/mcp-cache/tree/paper-en) | English draft, Chinese appendices, LaTeX sources, figures and PDFs |

Each manuscript branch contains a self-contained LaTeX project. Open `full.pdf` for reading or `main.pdf` for review with line numbers.

## Recompute the results offline

Use Python 3.11 or later to verify the archived counters and reproduce the aggregate results. These commands make no model calls.

```sh
git clone --branch experiment --single-branch https://github.com/zzhaire/mcp-cache.git mcp-cache-experiment
cd mcp-cache-experiment
python3 report.py
python3 -m unittest discover -s tests
```

For local MCP replays and fresh benchmark runs, see the [experiment README](https://github.com/zzhaire/mcp-cache/blob/experiment/README.md).
