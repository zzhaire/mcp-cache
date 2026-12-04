# 冻结的算法、正式集和冒烟集（ACL 2027）

更新：2026-12-03（当天重记冻结：轮初确认登录、提前读上限 3）。目标是 ARR 2027 年 1 月这一轮（截稿 2027-01-04，UTC−12）。

## 冻结的算法

- **主方法**：`unified`。它包含：
  - 同一轮重复写先拦一次（`recovery.repeat_write: confirm_once`）；
  - 轮初确认登录（`session.confirm_sign_in: turn_ahead`）：登录状态下读到的值，只在服务器本轮接受过这个登录后才交给模型。每轮开头，Host 给"附加块本轮会放出其值"的登录各发一次读来确认，确认后其余值就能直接放进附加块；
  - 每次决策最多提前读 3 个值（`prefetch.max_per_decision: 3`，原来是 8）。
  - 提前读只在轮初做，写之后不立即刷新（`prefetch.after_write: false`，2026-12-04 加入）；
  - 新消息再次问到之前某轮读过的慢变值时，这个值不再由 Host 担保，改为重新读（`ttl.renew_reasked`，2026-12-04 加入）。依据见 `docs/smoke-v5-report.md`。
  - 对话历史没被压缩时，同一个智能体之前某轮自己读过的值（结果还在它自己的对话里；块里给的不算，块不留在对话里），除非用户要求重查（again、current value(s)、latest、recheck），不再提前读（`prefetch.skip_seen`，2026-12-04 加入）。依据见 `docs/main-set-draft.md` 第 4b 节。
- **`unified_match`**：只作为消融里的一个变体，不并进主方法。
- **冻结记录**：`configs/freeze.json`，由 `./run freeze --reason "..."` 写入。它记下 30 个决定方法行为的文件、10 个数据文件和 17 个调度器预设的哈希：
  - 文件包括 Host（调度器、访问层、运行器和提示词）、我们的发布规则、相关工作和基线的实现、lab 服务器、预设文件；
  - 数据文件（2026-12-04 加入）：三套集合、`manifest.json`、三个数据集的改编 case（`data/recon-*-{tasks,cases}.json`）。改编 case 不进 git，要先 `./run prepare` 再 `./run recon-build <数据集>` 在本地重建，重建结果必须和冻结的哈希一致，否则 `tests/test_freeze.py` 失败；
  - 预设哈希是解析后的完整策略。`unified` 是 `5101c82ff792…`（2026-12-04 加入 `skip_seen` 之前是 `c889d73616bb…`，更早是 `bb8d1c28717f…`），`fixed_rules` 是 `8f4e4bc4d897…`。
- **故意不冻结的**：
  - 模型后端（`exp_core/model.py`）：加新模型不改变方法；
  - 判分和出表：结果可以离线重新判分；
  - case 构造脚本：case 由各自的文件固定。
- **防误改**：`tests/test_freeze.py` 在任何一项改动时失败；`./run freeze --check` 列出差异。确实要改，就带原因重新记录，并重跑受影响的部分。

注意：`code_sha256` 覆盖所有 `.py` 文件，包括判分和模型后端。正式运行要在这些都定下来之后，同一个代码版本一次跑完，否则主表会拒绝合并。

## 原任务池

`./run prepare` 生成 `data/{bfcl,appworld,tau2}-tasks.json` 和 `data/manifest.json` 里的划分，规则在 `data/prepare.py`。

- **顺序**：按 `sha256("20261116:" + id)` 排序，不看任何结果。
- **2026-12-04 按同一顺序扩充**：
  - 前 20 个原任务和 2026-11-16 的完全一样，其中前 10 个是开发集；
  - 新增的原任务全部进留出集，开发集和在开发集上做的所有调整都不受影响。
- **各数据集**：
  - BFCL：取涉及的类都被 lab 服务器支持的 multi_turn_base 任务（不含 TwitterAPI），共 60 个；
  - AppWorld：每个生成器取 1 个任务，先取 train 的生成器（和 11 月一样），再取 dev 里没用过的生成器，共 49 个；
  - τ² telecom：base 划分，共 60 个。
- **AppWorld 带上日期（R8）**：原任务 `specs.json` 里的 `datetime` 在改编时被丢掉了。现在第 1 轮开头会告诉模型今天的日期，比如"今年或去年发行"这类条件才有确定答案。所有 AppWorld 改编 case 都因此重建，2026-12-04 以前的冒烟结果和现在的数据对不上。

## 三套集合

`./run sets-select` 生成，规则在 `data/select_sets.py`，依据见 `docs/main-set-draft.md`（R1–R8）。

**入选条件**（不读任何方法的结果）：
- 参考解每轮不超过 16 步（协议上限），第 1 轮不超过 10 步：
  - 第 1 轮是原任务，还没有可复用的值；
  - 第 1 轮太长会稀释节省。
- 参考解在服务器上能跑通：回复或请求丢失类在固定规则强基线下检验，其余在无缓存下检验。
- 去掉冻结前被真实模型跑过的 4 个留出原任务（`TOUCHED`）：AppWorld `07b42fd_2`、`e85d92a_1`，BFCL `multi_turn_base_163`，τ² 一个 mobile_data 任务。

### 主表：`data/main-cases.json`

- **原任务**：留出集原任务按哈希顺序取，每个数据集最多 20 个，只要它有满足条件的主表族 case。
- **场景族**（R4，按机制定）：
  - 值不在模型眼前：回访（历史被压缩）、交接（换一个智能体）；
  - 登录状态变化：登录过期、登录作废。

| 数据集 | 原任务 | 回访 | 交接 | 登录过期 | 登录作废 | 合计 |
|---|---|---|---|---|---|---|
| AppWorld | 12 | 12 | 12 | 12 | 12 | 48 |
| BFCL | 20 | 20 | 20 | 20 | 20 | 80 |
| τ² | 20 | 20 | 20 | 20 | 20 | 80 |
| 合计 | 52 | 52 | 52 | 52 | 52 | 208 |

AppWorld 只有 12 个：37 个可用的留出原任务里，多数参考解第 1 轮超过 10 步，或者有一轮超过 16 步。

### 附录开销检查集：`data/appendix-cases.json`

- 和主表同一批原任务上的其余各族，共 347 条。
- 包括重复读、写后再读、外部易变和慢变、目录、临时故障、回复或请求丢失（有键、无键）。
- 用途：
  - 说明没有可复用的值时，方法多花多少；
  - 正确性底线。

### 冒烟集：`data/smoke-cases.json`

- **全部来自开发集**，和主表、附录不共用原任务（有测试检查）。
- **共 36 条**：
  - 主表 4 族，每个数据集各 2 条，尽量来自不同原任务；
  - 其余各族各 1 条，三个数据集轮流出；
  - 会话接力和无可复用内容的对照各 1 条。

### 运行顺序和统计

- **`order` 字段**：按这个顺序跑。数据集轮流、同一数据集内原任务轮流，跑到一半停下来，已跑的部分也是均衡的。
- **统计单位是原任务，不是 case。** 同一原任务的 case 共用环境和用户的话，不独立。置信区间按原任务做成组自助法（bootstrap），结果按数据集分开报。

lab 自建的 case（接力、长任务、并行等）是在看过结果后设计的，不放进主表，只作针对性分析，论文里要这样说明。

旧的正式集（`data/formal-cases.json`，259 条，26 个原任务）在 2026-12-04 被这三套集合替代，可以在 git 历史里找到。

## 怎么跑

`configs/smoke.json` 指向冒烟集，`configs/full.json` 指向主表。附录用 `--manifest` 指定。

冒烟集：
```bash
./run smoke --methods bare strong ours --scheduler unified --model <模型> --workers <并行数> --results-root results/smoke-v6-<模型>
```

主表：
```bash
./run full --methods bare strong ours --scheduler unified --model <模型> --workers <并行数> --results-root results/main-<模型>
```

附录开销检查集：
```bash
./run full --manifest data/appendix-cases.json --methods bare strong ours --scheduler unified --model <模型> --workers <并行数> --results-root results/appendix-<模型>
```

出表：
```bash
./run smoke-table --root results/main-<模型>
```

## 主指标

主指标是相对无缓存**节约了多少**，按这个顺序报：
1. **token**：输入加输出；
2. **请求数**：发给服务器的请求；
3. **思考轮数**：模型被调用的次数，也就是模型想了几轮。

时间是次要指标。正确性（全部做对、漏写、重复写、过时）不作为主指标，作为底线：省下来的前提是没有因此做错。

规模：冒烟集 34 × 3 = 102 次运行；正式集 259 × 3 = 777 次运行。这是每个模型、每次重复的数。

## 还没定的

- **主表放哪些方法**：现在是无缓存、固定规则强基线、`unified`。相关工作的实现（`rw_openai` 等）要不要进主表、放哪个，还没定。
- **用哪几个模型**：之前 DeepSeek 接口报 404，要先确认能用的后端，最好包括一个开源模型。
- **重复次数**：取决于预算和并行数。
