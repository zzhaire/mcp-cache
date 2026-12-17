# MCP-Cache 实验交接 · R2-E

2026-12-17 · 分支 `relay-and-hit-order` · [实验代码 3c63ae8](https://github.com/zzhaire/mcp-cache/commit/3c63ae83254950ec7fce7905c8edb8e6f949d03c)

**当前候选是 R2-E。请先复核 Token 收益是否稳定。** 目前只有开发冒烟数据，R4 尚未实现，300 例正式留出实验、消融与泛化均未启动。先用下面的命令复算，标准库即可，无需模型或原始数据。

```bash
git clone --branch relay-and-hit-order --single-branch git@github.com:zzhaire/mcp-cache.git
cd mcp-cache
python3 docs/r2e/check.py
```

## 1. 结果与判断

C1 为 OpenCode + DeepSeek-V4.1-Flash。S1-v2 含 AppWorld、BFCL、τ² 各两个原任务，每题三个变体。18 例只有六个独立原任务。每组使用同一批题。开发中保留全部题，单题剔除仅用于敏感性分析。

| 方法 | 远程请求 | 输入 | 输出（含推理） | 总 Token | 离线正确率 |
|---|---:|---:|---:|---:|---:|
| B0 裸跑 | 675 | 4,196,193 | 127,409 | 4,323,602 | 320/328 |
| B4 Merchant | 560 | 4,157,543 | 152,849 | 4,310,392 | 320/328 |
| Full Static Cache | 500 | 4,507,319 | 145,138 | 4,652,457 | 323/328 |
| **R2-E** | **448** | 4,012,789 | 154,438 | **4,167,227** | **326/328** |
| R3 | 389 | 4,029,029 | 179,549 | 4,208,578 | 326/328 |
| R3-B | 429 | 4,078,864 | 145,137 | 4,224,001 | 325/328 |

[逐题数据](smoke.csv)含主表八组和三组 R3 诊断，共 198 条。B0-P 仅加复用提示，B1、B3、B4、B5 分别适配工具目录、网关检索、语义答案缓存和分层缓存的工具层机制。Full Static Cache 启用 M1–M4，使用固定复用规则，关闭主动披露与预读。B2 FastMCP 是服务端对照，另列于论文附录 A。

- 远程请求包含目录、鉴权、业务调用、预读及重试。Token 按累计输入加输出统计，推理已包含在输出中。节省率为 1 − R2-E 合计 / 对照合计。
- 正确率按答案核对项汇总。开发中补充了等价表达复核，R2-E 由 278 项增加到 326 项，其中歌单题增加 45 项、漫游题增加 3 项。歌单题本身占 159/328 项。正式评测前冻结规则，另查写入副作用。模拟转账应执行一笔，R2-E 执行两笔，保留该记录，不为单题写特例。
- 相对 B0，R2-E 少 33.63% 请求和 3.62% Token。Token 节省率的探索性 95% 区间为 −0.78% 至 7.15%。相对 Full Static Cache，分别少 10.40% 和 10.43%。R3 请求更少，但多用 41,351 Token，且改变了逐轮授权确认。暂保留 R2-E。

## 2. 先查这三条轨迹

| 任务标识（省略 recon-） | R2-E 相对 B0 的 Token 增量 | 要核对的问题 |
|---|---:|---|
| appworld-c901732_2-gain_pipeline | −214,451 | 少做哪些读取，完成进度是否一致 |
| tau2-2-refused_retry | +96,550 | 输入增加 98,078，检查历史重放和额外模型请求 |
| tau2-1-combo | +77,016 | 输入增加 74,425，区分重试、工具返回和披露文本 |

18 题净省 156,375 Token，11 题节省。去掉歌单题后，另外 17 题合计多用 58,076（输入 +26,014，输出 +32,062），请求仍少 28.82%。不能直接把增量归因于披露。按 B0 的可避免读取比例分组也受同一题影响。

## 3. 代码从哪里看

1. [启动脚本](../../scripts/r2e.py)和[策略](../../rc_policy.py)共同定义 R2-E。以 unified_team 为基础，使用 scoped 选择器，按轮确认授权，关闭预读，保留审计与读取观测。R2-D 省去空状态提示，同一接收方每轮只看一次未变的已完成操作。E 在 D 上关闭 reuse_hint。只加载 Ours 策略不能复现 E。
2. [运行循环](../../exp_core/runner.py)负责重查、披露和工具执行。[intent_cache](../../ours/intent_cache.py)过滤有效、可见、未展示的候选，[r7_selector](../../ours/r7_selector.py)在 [r6_selector](../../ours/r6_selector.py) 的单项选择上补齐集合。[publication](../../ours/publication.py)处理操作提示。内部 r7 文件名沿用旧编号。
3. [OpenCode 适配层](../../scripts/flash_c1.py)约束输出格式，底层 [flash_opencode](../../scripts/flash_opencode.py)统计用量。历史批次 5ade3872，核心代码 fdcc0085，策略 dc0e0850，任务集 afe94895。完整校验值见 [lock.json](../../configs/r2e/lock.json)。适配器入口已改为可移植路径，新运行的协议哈希会变化。

## 4. 复跑候选

沿用仓库 README 安装 Python 依赖，准备三个基准原始数据和各自的运行环境。复制 configs/environment.example.json 为 configs/environment.local.json，设置本机 AppWorld、τ² 路径。将 model_backend 设为 traex，model_cli 设为仓库中 scripts/flash_c1.py 的绝对路径。该入口调用 OpenCode，需本机可用的 paratera/DeepSeek-V4.1-Flash 路由。不要提交凭据。

```bash
# 已有与锁匹配的重构数据时跳过生成和修复
./run recon-build bfcl tau2 appworld
python scripts/r2e.py --prepare
python scripts/r2e.py
python scripts/check_flash_c1.py
for name in publish scheduler model_accounting; do
  python -m unittest discover -s tests -p "test_${name}.py"
done
```

--prepare 备份并修正本地生成数据中 BFCL-173 三个变体的工单归属与编号。默认预检只查代码、策略、任务哈希，不访问模型。预检通过且模型路由可用后，以下命令会产生模型费用，按顺序运行 18 例，需指定新目录。

```bash
python scripts/r2e.py --run results/r2e-replay-01
```

仓库提供候选执行入口和已复核计数。check.py 只复算历史汇总，不能给新轨迹判分。原始轨迹、开发期离线复核脚本、外部数据和本机配置未随仓库发布。需要逐步追踪时，从原实验机的 evaluation-review 目录取 model-runs/C1/S1-18-R2-E、s1-audit/paired、r2-study/evaluate.py 和 r2-study/sensitivity.py。核对用量及同一套离线判分后再比较新结果。

## 5. 下一轮 R4 提案（待讨论）

- 先用三条轨迹分解输入、输出、推理和重试。若重复披露确实导致增量，再试一个改动，例如上下文未压缩且证据仍可见时跳过重复披露。可参考 ContextRender 的选择思路，避免按任务名称加规则。
- 保留 R2-E 的锁和结果，新建候选配置。每轮只改一个变量，在同一批 18 题上比较正确率、请求和 Token。500 次以内是开发参考，另看逐题胜负、按原任务聚合和去掉最大收益题后的变化。不要用正式留出结果调参。
- 等候选稳定后再做 §4.3–4.5 的机制、必要重查和披露预算实验。§4.6 用 C1–C5 区分模型与框架变化。主实验 300 例与开发任务按原任务隔离。
