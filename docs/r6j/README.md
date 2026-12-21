# R6-J 实验交接 · ACL 4.2–4.4

先在仓库根目录运行以下命令。首条只用 Python 标准库，从逐例计量和判分记录复算主表、消融汇总与图中构成，不访问模型。后两条需要仓库依赖及 NumPy，校验冻结代码、策略和向量，不要求生成任务。

```bash
python3 docs/r6j/check.py
python3 docs/r6j/reproduce.py main --code-only
python3 docs/r6j/reproduce.py ablation --code-only
```

## 从哪里看代码

以分支 relay-and-hit-order 的 96bdacb 为基础。根目录仍提供 R2-E。入口 [reproduce.py](reproduce.py) 在临时目录组装运行环境，先覆盖 [main](main) 的五个实现文件，消融时再覆盖 [ablation](ablation) 的两个文件。两套代码有独立哈希。直接调用根目录 Ours 会漏掉 J 的修改。

- [工具目录](main/ours/catalog_render.py) 负责排序、精简和按需展开，使用本地向量。vectors.npz 是两轮共用的预热向量，未命中的文本仍需本地嵌入模型。
- [主循环](main/exp_core/runner.py)、[访问路径](main/exp_core/access.py)、[状态管理](main/exp_core/scheduler.py)、[主动披露](main/ours/publication.py) 负责工具调用、会话更新与历史复用。预读关闭。
- [消融清单](ablation/lock.json) 固定策略和运行顺序。变体均从完整 Ours 派生，开关见 reproduce.py 的 arm 函数。NoM1 仍保留目录精简，NoM2 同时移除读取候选和替答，NoM3 允许正常登录，NoM4 保留基础写入约束。

## 已有结果与边界

[4.2 主表](main/comparison.csv) 使用 OpenCode + DeepSeek-V4.1-Flash。每组 294 例来自 98 个原任务。论文比较七个对照与 R6-J，另留 R2-E 供追溯。R6-J 独立复跑 294 例，124 例曾用于开发验证。合计 7,282 次请求、48,759,109 Token。相比 B0 节省 29.05% 请求和 28.01% Token，相比 Full Static Cache 节省 5.02% 和 28.71%。输入含缓存输入，输出含推理，本地计算未折成 Token。

原复评为 3,503/3,607 项，补充复核为 3,583/3,607 项。后者是看过回答后补的等价匹配，仅作敏感性分析。原复评差的区间均跨零，不能宣称等效。剔除仅完成标记差异后仍有 65 例写入与参考不符。逐例文件可复算汇总，原始答案和轨迹未入库，无法据此独立重判每一项。

[4.3 消融](ablation/results.csv) 包含 96 例（29 个原任务）× 8 组，加上四个模块各 24 例，共 864 条。与主实验重合 41 例，单独统计。19 次基础设施异常补跑，4 次模型格式失败保留成本计零分。R6-J 项均 99.26%，M2 占 1,064/1,222 项，例均 91.32%。两个口径都不能代表完整任务成功率。

- 精简目录相对完整目录节省 29.79% Token。相对固定 Top-18 省 2.60%，区间跨零。
- 读取披露与替答一起开启，相对均关闭少 16.93% 远程请求。相对仅替答，模型少发起 221 次读取，远端读取少 16 次，全部请求只少 1 次。
- M1–M4 分别缓存工具元信息、读取结果、鉴权会话和操作记录。各模块独立配对，不能将专项收益相加或当作存储比例。M2 专项少 37.06% 请求、14.54% Token。M4 收益未确认。
- 用 python3 docs/r6j/ablation/report.py 重建消融表和按来源分层、按原任务聚类的 10,000 次配对重采样区间。sensitivity_cases.py 重建例均。图见 [主实验](figures/main.pdf) 和 [消融](figures/ablation.pdf)，消融图仍在讨论。绘图脚本 figures/draw.py 需要 matplotlib、pandas、numpy、Pillow、pypdf。

## 复跑与下一步

沿用 [R2-E 数据准备](../r2e/README.md) 第 4 节。生成三类重构任务并校验本地环境，先执行以下无费用预检。若任务哈希报错，核对数据版本和生成步骤，勿直接改锁。

```bash
python3 docs/r6j/reproduce.py main
python3 docs/r6j/reproduce.py ablation
```

实际运行需本地环境文件、scripts/flash_c1.py 的绝对路径、可用的 OpenCode 路由和本机授权。加 --run 会产生费用。以下示例各跑一个任务，去掉 --limit 1 分别为 J 的 294 次和消融 864 次，串行运行。输出必须用新目录，异常停止。该移植入口不自动重跑外部对照，不会覆盖历史结果。环境与适配器路径可变，新批次单独记录协议。

```bash
python3 docs/r6j/reproduce.py main --run ../j-test --limit 1
python3 docs/r6j/reproduce.py ablation --run ../j-abl-test --limit 1
```

**下一步是 4.4 回放，待对齐后执行。** 使用原实验机 evaluation-review/model-runs/C1 下 B0、B0-P、Full Static Cache、R6-J 的正式轨迹，每组 294 例。逐例对齐 main/reviewed-verified.csv 的成本，核实批次与策略。单列模型读取、本地替答、转发前失败、远端读取、重试和所有 MCP 请求。判定可避免重复时检查当时的用户重查要求、权限、证据覆盖、期间写入和时效，区分模型已可见与仅本地可复用。证据不全单列未知，不以缓存命中或参数相同直接定性。B0 与 B0-P 支撑引言动机。消融轨迹单列。不要提交密钥、用户环境或原始工具响应。
