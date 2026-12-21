# mcp-cache
[ACL R6-J 主实验、消融代码与交接说明](docs/r6j/README.md)


面向多步智能体的远程 MCP 通信与运行时协同优化：实验代码。

这个仓库目前包含两部分：

- **可控的 MCP 实验服务器（lab）**：`exp_core/lab/`、`exp_core/adapters/server.py`。一个可以注入故障、外部变化、登录失效和目录变更的 MCP 服务器，带每个工具的契约（读写类别、新鲜度分级、读写的资源、是否支持操作键）。说明见 `docs/lab-server.md`，极端场景见 `docs/lab-stress-cases.md`。
- **M1–M4 缓存调度器**：`exp_core/scheduler.py`、`exp_core/scheduler_policy.py`、`ours/`，参数在 `configs/scheduler-presets.json` 和 `ours/scheduler.schema.json`。`default` 预设与设计稿一致。说明见 `docs/m1-m4-scheduler.md`。

- **case 的构造代码**：`data/lab_long.py`（长任务、双智能体）、`data/lab_gain.py`（回访、多步查询、三智能体交接、对照）、`data/lab_par.py`（几个智能体同时工作）、`data/recon/`（把三个公开数据集接到实验服务器后面，并叠加 14 类场景）。

其余代码（`exp_core/runner.py`、`exp_core/matrix.py` 等）是驱动一次运行和汇总结果所需的框架。

## 当前进度

2026-12-17 更新见 [R2-E 实验交接](docs/r2e/README.md)，包含 S1-v2 逐题结果、离线复算和候选运行入口。

12-12 到 12-15 的改动、测得的问题和未定事项见 [docs/iterations-2026-12-15.md](docs/iterations-2026-12-15.md)。下面是更早的结论，其中的数字用的是旧口径。

最新的结果和已知缺陷见 [docs/report-brief.md](docs/report-brief.md)。要点：

- 发到服务器的请求稳定减少三到六成。
- 决策前把什么交给模型，有几条发布规则：
  - `default` 预设是设计稿 4.3 的规则，只交本轮读过的结果。它只省请求。
  - `publish_replacements` 预设只交仍然有效、但模型眼前没有的结果。在有可以直接回答的轮次的任务上，模型调用轮数少两到三成。这条规则还没有写进设计稿。
  - `publish_focused` 预设在上一条的基础上只交当前问题提到的结果，并且用新的一段替换旧的一段。它去掉了上一条在并行多智能体下多花令牌的问题。
  - `unified` 预设是一条用于所有场景的规则：只交和当前问题有关的结果、放在对话末尾、Host 提前重读问题涉及的失效值、换任务时只留登录和不变的数据。八条 case 上轮数都少两到三成，代价是多发一些请求。
- 真实模型只跑过 35 条 case、一个模型，结论还很初步。

## 运行

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
cp configs/environment.example.json configs/environment.local.json   # 按本机路径修改
./run lab-check                    # 不调用模型的机制检查
./run lab-check --suite all --server   # 同时走真实 MCP 服务器并核对
./run long-build && ./run gain-build && ./run par-build   # 生成长任务、四条新 case 和并行 case
./run recon-build bfcl             # 生成公开数据集的重构 case（需要原数据集）
./run recon-check bfcl             # 对重构 case 做机制检查
python -m unittest discover -s tests
```

## 没有包含的内容

- 取自或派生自 BFCL、τ²-bench、AppWorld 的任务数据。相关代码在 `data/recon/` 和 `exp_core/lab/domains/`，需要自行获取原数据集后用 `./run recon-build` 生成；依赖这些数据的测试在没有数据时会失败或跳过。
- 运行结果和本机配置。
