# 把全套实验交给另一台机器跑（2026-12-10）

论文需要的对比臂一共 24 条，分三批跑，三条命令（批 ① 和 ③ 有重叠的臂，合 29 臂次）：

```bash
.venv/bin/python scripts/arm_sweep.py --config configs/full-v6.json          --all --repeats 3 --arms b0,b0p,b5_mehan,ours,ours_ttl8,cache_only_plain,disclose_only_plain,cache_only,disclose_only,disclose_all,disclose_all_budget,disclose_all_ttl8,disclose_all_budget_ttl8,covered,srvcache,no_rsi,no_m1,no_m2,no_m3,no_m4 --results-prefix results/main-v6-arms   --live
.venv/bin/python scripts/arm_sweep.py --config configs/rw-v6.json            --all --repeats 3 --arms b1_openai,b2_fastmcp,b3_gateway,b4_merchant                                                        --results-prefix results/rw-v6-arms     --live
.venv/bin/python scripts/arm_sweep.py --config configs/full-v6-ablation.json --all --repeats 3 --arms ours,no_m1,no_m2,no_m3,no_m4                                                                        --results-prefix results/ablation-v6-arms --live
```

规模：**23,040 次运行**（主表 300 例 × 20 臂 × 3 次重复，相关工作 300 例 × 4 臂 × 3，
存储消融 96 例 × 5 臂 × 3），模型 `claude-haiku-5-5`，步数预算按参考解给
（`max_steps: "reference"`，实际落在 16–46 步，中位 25 步；同一例所有臂拿到的预算完全一样）。
`workers 1` 约 1,407 机时，花费约 $971——细账和"额度不够时先砍哪里"见第三节。

别的章节都是为了保证"他跑出来的数能和我们的放进同一张表"。

---

## 一、他那台机器上要有什么

| | 说明 |
|---|---|
| **仓库，同一个 commit** | 运行记录里的 `code_sha256` 是整份代码的哈希，代码差一个字就不是同一次实验。先提交并告诉他 commit id，让他 `git checkout` 到那个点 |
| **`.venv` 和依赖** | 按仓库根目录的 `pyproject.toml` 装 |
| **AppWorld（含数据）** | **运行时真的要用**，不只是建题用：`exp_core/lab/domains/appworld.py` 读 `APPWORLD_ROOT/data/api_docs/standard/*.json`，并用它自己的 Python 起 domain worker |
| **tau2-bench** | 同理，`TAU2_ROOT` 加它自己的 Python |
| **模型 CLI** | 我们走的是**本机 CLI 子进程**（`traex` / `codex` / `claude`），见下面"用 API 跑"一节——**必须是 CLI，不能自己调 API** |
| **套件包 `main-v6-suite.tgz`** | git 里没有的那部分，见下 |

### 「用 API 跑」是哪一种

这件事必须先说清楚，两种意思差别很大：

**可以：`claude` CLI 用 API key 计费。** 他在环境里设 `ANTHROPIC_API_KEY`，
`model_backend` 还是 `"claude"`。我们起 CLI 用的是 `subprocess.Popen(..., cwd=cwd)`，
没有清环境变量（`exp_core/model.py`），所以 key 直接传进去。后端、命令行参数、
系统上下文、token 口径全不变，结果行里 `model_backend` 记的还是
`claude subprocess (includes CLI system context)`，我这边 `verify` 能对上。
唯一的区别：API 认证不返回 `rate_limit_event`，所以记录里 `quota` 是 `None`
（`exp_core/model.py:310` 已经容错，不会崩），额度百分比看不到了，改成按 token 估钱。

**不可以：自己写脚本直接调 Messages API。** 三条具体理由：

1. 框架只有三个后端，全是 CLI 子进程（`exp_core/model.py:16` 的
   `BACKENDS = ("traex", "codex", "claude")`），没有 HTTP API 后端——要新写一个，
   还得重新校准，而且所有臂都得重跑才能互相比。
2. CLI 会注入自己的系统上下文，结果行里那句 `includes CLI system context` 就是指这个。
3. 冻结的 token 口径是 `input_tokens − cached_input_tokens + 1180×model_calls`，
   其中 **1180 是 CLI 那段每轮重读的缓存前缀的实测长度**
   （`exp_core/runner.py:226` 的 `PROMPT_CACHE_FLOOR`）。换成裸 API，这个常数不成立，
   token 那一列直接废掉——而 token 是我们三个主指标之一。

### `configs/environment.local.json`

每台机器一份，不进 git（`MCP_EXPERIMENT_ENV` 可以指到别处）。他要填的键：

```json
{
  "work_dir": "/他的/工作目录",
  "model_backend": "claude",
  "claude_cli": "/他的/claude",
  "model_concurrency": 8,
  "appworld_root": "/他的/appworld",
  "appworld_python": "/他的/appworld/.venv/bin/python",
  "tau2_root": "/他的/tau2-bench",
  "tau2_python": "/他的/tau2-bench/.venv/bin/python"
}
```

### 套件包：git 里没有的那 52 MB

`data/recon-*-tasks.json`（AppWorld 14 MB、BFCL 7.5 MB、τ² 30 MB）是重建出来的题库，
`.gitignore` 把它挡在仓库外，**所以克隆下来的仓库里没有 case 指向的那些题**。
他可以自己 `./run recon-build` 重建，但重建读的是他那份 AppWorld 和 τ²，
而 12-10 给 AppWorld 补的三句措辞在 `data/recon/appworld.py` 里——
任何一处不同，case 就不同，跑出来的数就不能和我们的并排放。所以直接发给他：

```bash
.venv/bin/python scripts/handoff.py suite --out main-v6-suite.tgz
```

打出来 **2.1 MB**（题库是 JSON，压得很狠），里面是三个题库文件、两个 case 文件和一份
`MANIFEST.json`（各文件的 sha256、git HEAD、`run_config_sha256`、`code_sha256`）。
他在仓库根目录解开：`tar -xzf main-v6-suite.tgz`。

---

### 一个包搞定

不想分开发代码和套件的话，打一个完整交接包：

```bash
.venv/bin/python scripts/handoff.py package --out mcp-cache-handoff-20261210.tgz
```

里面是九个 `data/` 下的文件（解包就落到位）、`MANIFEST.json`，和一页简明说明
`HANDOFF.md`（源文件 [handoff-readme.md](handoff-readme.md)）。约 2.1 MB，解开 52 MB。
**不叫 README.md**——包是按在仓库根目录解开设计的，那个名字已经被仓库自己的 README 占了。
对方核对时 `handoff.py check` 直接读包就行，不用先解开。

九个文件分两类：六个是重建题库和 case 文件（`main-v6-cases`、`smoke-v6-cases`、
`ablation-cases`、三个 `recon-*-tasks`），另外三个是**原始 benchmark 任务池**
（`appworld-tasks.json`、`bfcl-tasks.json`、`tau2-tasks.json`，一共 512 KB）。
后三个是 12-10 晚补进来的：`data/manifest.json` 把它们的 sha256 冻死，
而 `exp_core/cli.py` 在**每次** `./run` 开头验一遍（`--dry-run` 也验），
所以少了它们连空跑都起不来；对方也没法自己造，重建出来的字节不可能一样。

同一晚还把 `related_work/` 从 `.gitignore` 里拿了出来。那 13 个文件是我们自己写的
适配器（约 80 行），而 `exp_core/methods.py` 在模块顶层就 import 它们——之前的 clone
连 `import exp_core.runner` 都过不去，三批全废，不是只有相关工作那四条臂。
它们还计入 `code_sha256`，所以照论文重写也永远对不上要求匹配的那个哈希。

## 二、开跑前的三步核对（都不花额度）

```bash
.venv/bin/python scripts/handoff.py check main-v6-suite.tgz
```

九个文件加两个哈希、三批各自的 `run_config_sha256` 全是 `ok` 才继续。**为什么非要这一步**：运行记录里的 `suite_sha256`
在套件按同名重建后不会变（12-09 踩过，九次运行共用一个指纹、事后分不开），
所以必须比文件本身。

```bash
./run full --config configs/full-v6.json --dry-run
```

`jobs` 要是 **600**（300 例 × 2 臂，每次重复一遍），`step_budget` 是 `reference`，
`run_config_sha256` 要等于 `MANIFEST.json` 里的那个值——**以 MANIFEST 为准**
（上一步的 `check` 已经替他比过了；打这份文档时是 `34cda3d894cfdd42…`，
套件以后要是重建过，文档里这个数就旧了，MANIFEST 不会）。

```bash
./run full --config configs/full-v6.json --cases recon-appworld-6bdbc26_1-combo --cases recon-bfcl-167-combo --cases recon-tau2-10-combo --repeats 1 --results-root results/preflight
```

三个数据集各一例（各自最便宜的那一例，预算 22 / 16 / 19 步），**6 次运行、约 25 分钟、0.15 个百分点额度**。
最容易在别人机器上出问题的就是 AppWorld 和 τ² 的环境起不来，只跑 BFCL 一例验不出来。
**预检一定要用单独的 `--results-root`**：和正式结果混在一个目录里，出表时会把这 6 次也算进去。
跑完看一眼 `results/preflight/*/*/matrix-summary.jsonl` 里 6 行都是 `"status": "completed"`。

---

## 三、正式跑：三批，17 条臂

论文要的对比臂一共 24 条——清单见 [arms.md](arms.md)，脚本里就是 `scripts/arm_sweep.py`
的 `ARMS`。一批一条命令，**每条臂落到自己的结果目录**，互不干扰；中断了原地重跑同一条
命令就接着跑（身份对得上的任务会跳过）。

先**不加 `--live` 空跑一遍**，只规划不花额度，会打出每条臂的任务数和策略哈希。
三批应当分别是 20 臂 / 18,000 次、4 臂 / 3,600 次、5 臂 / 1,440 次。

### 批 ①：主表 + 消融（20 条臂，300 例 × 3 次）

```bash
.venv/bin/python scripts/arm_sweep.py --config configs/full-v6.json --all --repeats 3 --arms b0,b0p,b5_mehan,ours,ours_ttl8,cache_only_plain,disclose_only_plain,cache_only,disclose_only,disclose_all,disclose_all_budget,disclose_all_ttl8,disclose_all_budget_ttl8,covered,srvcache,no_rsi,no_m1,no_m2,no_m3,no_m4 --results-prefix results/main-v6-arms --live
```

| 臂 | 论文行 | 回答什么 |
|---|---|---|
| `b0` | B0 | 不用缓存，连复用提示都没有——**三个主指标的分母就是它** |
| `b0p` | B0-P | 无缓存 + 复用提示：提示本身值多少 |
| `b5_mehan` | — | Mehan；复现状态是 `diagnostic_control`，正式跑放得过 |
| `ours` | Ours | 裸 `unified_team`（`full-v4`…`full-v6` 配置里的那个） |
| `ours_ttl8` | Ours | `unified_team` + 12-09 的调参（`failure_ttl` 8、块 4096/12） |
| `cache_only_plain` / `disclose_only_plain` | A | 把联合机制拆成"缓存"和"披露"两半，基准是 `ours` |
| `cache_only` / `disclose_only` | A | 同上，基准是 `ours_ttl8` |
| `disclose_all` / `disclose_all_budget` | B | 全量披露，基准是裸 `unified_team` |
| `disclose_all_ttl8` / `disclose_all_budget_ttl8` | B | 同上，基准是 `ours_ttl8` |
| `covered` | B | 块里加一句"本步可直接作答"：省一步才是省 token |
| `srvcache` | 2×2 | ours + 服务端响应缓存：传输层和上下文层叠不叠加 |
| `no_rsi` | RSI | 换成调参之前的 `unified`：收益里有多少不靠调参 |
| `no_m1` … `no_m4` | E3 | 四块存储各关一块 |

**为什么 Ours 有两条，B 组也有两份。** 仓库里现在并存两个"主臂"：

- `configs/full-v4/v5/v6.json` 用的是**裸 `unified_team`**（`failure_ttl` 4、块 8192/24），
  12-10 那次 17 臂 sweep 跑的也是它；`exp2-no-m*`（E3）和 `exp2-disclose-all*`（B）都按它写。
- `configs/experiments/exp3-ours-ttl8.json` 是 **`unified_team` + 三处调参**
  （`failure_ttl` 4→8、`budget_bytes` 8192→4096、`max_items` 24→12）。
  [combo-results.md](combo-results.md) 管它叫"组合主表的 ours 臂"，并记着这三处调参把
  token 从比 bare 贵 8.3% 变成省 13.1%；A 组那两条（`exp4-cache-only`、`exp4-disclose-only`）
  就是按它写的，[field-disclosure.md](field-disclosure.md) 也要求 B 组和它同参。

**2026-12-10 定了：论文的 Ours 是裸 `unified_team`。** 判据是 main-v6 自己的构成——
55 个只用 M4 的 case 里只有 10 例是 `refused_retry`（吃 `failure_ttl`），
另外 45 例（`transient` 13、四个 `lost_*` 各 8）走的是重试／幂等那组开关、
和 `failure_ttl` 无关，所以"不用 ttl8 则 M4 消融读成 0"在这张表上不成立；
而唯一干净的配对（`results/ttl8-paired-20261210`，7 例 × bare／ttl4／ttl8，同代码同预算）
里 ttl8 三个主指标全更贵（剔掉触预算的例后只剩 2 例可用：轮数 +15%、请求 +14%、
token +18%，都在漂移量级内；7 例原始方向是 4/7 例轮数更差）。ttl8 确实让 M4 的失败记忆
从 0 次命中变成 3 次（全在 combo 例上），机制是真的——但代价落在要省的那三个指标上。

所以 **A／B 两组各有两份基准，都跑**：`*_plain` 那一份配裸预设主臂（论文报这一份），
原来那一份配 `ours_ttl8`（[combo-results.md](combo-results.md) 的组合表靠它复现）。
`exp4-cache-only-plain.json`、`exp4-disclose-only-plain.json`、
`exp4-disclose-all-ttl8.json`、`exp4-disclose-all-budget-ttl8.json` 都是 12-10 建的；
`tests/test_serve_hits.py` 现在守着"每一对只和自己的基准差一个开关"，
以及"两对不共用基准"。E3（`exp2-no-m*`）本来就是裸预设版本，不用动。
`ours_ttl8` 继续跑（多 900 次 ≈ $38）：300 例 × 3 次重复回来之后若方向翻过来，
改主意只是换一行表。

### 批 ②：相关工作四条臂（走 `smoke`，不是 `full`）

```bash
.venv/bin/python scripts/arm_sweep.py --config configs/rw-v6.json --all --repeats 3 --arms b1_openai,b2_fastmcp,b3_gateway,b4_merchant --results-prefix results/rw-v6-arms --live
```

B1 OpenAI SDK 工具 hint、B2 FastMCP 响应缓存、B3 MCP Gateway、B4 Merchant。

**为什么这一批不是 `full`。** `exp_core/cli.py` 有一道门：正式跑（`profile == "full"`）
拒绝任何 `reproduction_status == "partial_adaptation"` 的方法，而这四个实现正是部分适配、
不是对原系统的忠实复现。所以 `./run full` 会直接报
`formal baseline reproduction pending: openai, fastmcp, gateway, merchant`
（旧的 `configs/full.json`、`full-v2`、`full-v3` 列了这四条，现在也因此跑不动了）。
`configs/rw-v6.json` 把 profile 写成 `smoke`，让这四条臂跑主表那 300 例，
**门禁留着不动**——论文里这四行也要按"部分适配"写，不能说成复现。
它的 `run_config_sha256` 和批 ① 相同（profile 不进哈希），所以能和 `b0p`／`ours` 按 case 配对。

### 批 ③：四块存储的专用消融集（96 例 × 3 次）

```bash
.venv/bin/python scripts/arm_sweep.py --config configs/full-v6-ablation.json --all --repeats 3 --arms ours,no_m1,no_m2,no_m3,no_m4 --results-prefix results/ablation-v6-arms --live
```

批 ① 里已经在 300 例上关过四块存储，这一批还要跑，是因为**主表上 M3 和 M4 根本看不出来**
（见 [datasets.md](datasets.md) 的消融集那节：主表 48 例上实测关掉 M3、M4 的请求数变化都是 0%）。
`data/ablation-cases.json` 的 96 例是为这四块各造 24 例的，M3／M4 只在这里会动。
这一批自带 `ours` 基线，不复用主表的——case 集不同，不能混着比
（`scripts/ablation_table.py` 会拦跨代码版本的拼接）。

### 只想先跑主表那两条臂

额度紧的话，批 ① 可以只跑 `--arms b0,b0p,ours`（2,700 次），
或者退回原来那条单命令（只有 `bare[+hint]` 和 `ours`，1,800 次）：

```bash
./run full --config configs/full-v6.json --results-root results/main-v6
```

但 **`b0` 那一条别省**——论文三个主指标的分母用的是它，而 `full-v6.json` 里的 `bare`
默认带复用提示，跑出来是 `b0-P`。

### 四件必须注意的

1. **`--results-prefix` / `--results-root` 一定要显式给。** `full-v2`…`full-v6` 默认全落到
   `results/full/rep*`，两套不同的 case 混进一个目录事后分不开。
2. **别手动传 `--scheduler`、`--ours-policy-file`、`--max-steps`、`--methods`。**
   臂的定义都在 `scripts/arm_sweep.py` 的 `ARMS` 里（它自己会把这些参数传给 `./run`）；
   命令行再给一次就盖掉了，那就是另一次实验。
3. **`--repeats 3` 不要改成 1。** 三次重复是用来量"同一条臂自己的摆动"的，没有它，
   出表时所有数字都会标成"未经验证"（12-09 就是这么报错过一次；后来实测同一条臂
   在两次重复之间能摆 9–16 个点）。
4. **跑的时候别动代码。** 任务身份是 `(case_id, 臂, policy_sha256, code_sha256,
   run_config_sha256)`，中途改代码会让后面的任务换个身份从头跑。
   `code_sha256` 算的是 `run`、`pyproject.toml`、`exp_core/` `ours/` `related_work/` `data/`
   下所有 `.py`，加上 `exp_core/contracts/*.json` 和 `ours/*.schema.json`
   （`exp_core/runner.py:52`）——**`data/` 下的 .py 也在里面**。
   `docs/`、`tests/`、`scripts/`、`configs/` 不在里面，跑的时候改这些不影响身份
   （但改 `configs/` 会改 `run_config_sha256`，一样别动）。

### 要多久、花多少钱

单次用时按已有的 2935 次真实运行（`bare` 中位 249 s、`ours` 中位 195 s）；
臂间差价按 `results/v4-arms` 里同一批 case 上的实测比值（`ours` = 1.00：
`b0` 1.09、`b0p` 1.12、`b2` 1.13、`b4` 1.13、`b5` 1.08、`cache_only` 1.04、
`b3` 0.96、`b1` 0.91）。没单独跑过的 `ours` 变体按 `ours` ±5% 估。

| 批次 | 臂 | 运行数 | 机时（`workers 1`） | 钱 |
|---|---|---|---|---|
| ① 主表 + 消融（300 例） | 20 | 18,000 | 1,060 | ≈ $759 |
| ② 相关工作（300 例） | 4 | 3,600 | 266 | ≈ $152 |
| ③ 存储消融（96 例） | 5 | 1,440 | 81 | ≈ $60 |
| **合计** | **29 臂次** | **23,040** | **1,407** | **≈ $971** |

- 并行怎么配、能压到多快，见下面"赶时间就并行"那节。一句话：`--workers` 不是天花板，
  `model_concurrency`（默认 8，按整台机器算）才是。
- 订阅额度计费：按 12-10 实测刻度（1 个百分点 ≈ $4 haiku，整桶约 $400 ≈ 100 个百分点），
  $971 **≈ 243 个百分点，两桶半周额度**，`five_hour` 窗口肯定会被打满。
  有 API key 的话走 API 省事得多。
- 价钱按 Haiku 5.5 列表价（提示 ≤100K 档：输入 $0.10/M、输出 $0.50/M、缓存读 ≈ $0.01/M）。
  实测每次调用提示中位 28.8K、90 分位 43.6K，但 **2.9% 的运行平均提示超过 50K**，
  末轮约为平均的两倍，这些运行的最后几轮会跨到 100K 以上那一档（贵 5 倍）——
  所以上表是下界，留 15–20% 余量更稳。

**额度不够时先砍哪里**：把消融那十五条臂从 300 例挪到 96 例那一批，24 条臂一条不少，
总量降到 12,996 次 / 832 机时 / **≈$551（≈138 个百分点）**：批 ① 只留
`--arms b0,b0p,b5_mehan,ours,ours_ttl8`，批 ③ 改成
`--arms ours,ours_ttl8,cache_only_plain,disclose_only_plain,cache_only,disclose_only,disclose_all,disclose_all_budget,disclose_all_ttl8,disclose_all_budget_ttl8,covered,srvcache,no_rsi,no_m1,no_m2,no_m3,no_m4`。
代价是消融的统计单元从 300 例（n_eff 100）掉到 96 例，A／B／RSI 三组的区间会宽一截。
再紧一步就是先只跑批 ① 的 `b0,b0p,ours,ours_ttl8`（3,600 次 / ≈$160），把主表那张图先定下来；
A／B 两组里 ttl8 那一份（`cache_only`、`disclose_only`、两条 `disclose_all_*_ttl8`）
只有复现组合表时才要，缺额度可以最先砍它们。

## 赶时间就并行

默认 `workers: 1` 是最慢的跑法。能动的有三处：

1. **`--workers N`**（每条 `./run` 自己的并发）。每次运行会自己占一个空闲端口
   （`exp_core/runner.py` 的 `free_port()`），所以并行的运行之间不会抢端口。
2. **`model_concurrency`**（写在 `configs/environment.local.json`，**默认 8**）——
   **这才是真天花板**。它是 `exp_core/model.py` 里一个用文件锁实现的槽位池，
   **按整台机器算、跨进程共享**：`--workers 16` 或者三批同时开三个终端，
   在飞的模型调用仍然只有 8 个。要更快就把这个值调大，`--workers` 跟着调大。
3. **三批同时跑**。三条命令写的是不同的 `--results-prefix`，互不干扰；
   批 ① 里 20 条臂也可以按 `--arms` 切开，分给几台机器。

1,407 机时按不同配法大概是：

| 配法 | 墙上时间 |
|---|---|
| 一台，`--workers 8`（默认 `model_concurrency`） | ≈ 176 h（7.3 天） |
| 一台，`model_concurrency 16` + `--workers 16` | ≈ 88 h（3.7 天） |
| 两台，各 `--workers 8` | ≈ 88 h |
| 四台各 8，或两台各 16 | ≈ 44 h（1.8 天） |

多台机器最省事的切法是按臂切：批 ① 的 20 条臂拆成几份 `--arms`，每台一份，
各自 `--results-prefix results/main-v6-arms`（目录名一样没关系，每条臂自己一个子目录，
回传时合起来就行）。**每台机器都有自己的锁池**，所以台数是线性的，`model_concurrency` 不是。

两个代价，都不影响结论：

- **只有次要指标"时间(s)"那一列会被污染**，三个主指标（token、请求数、思考轮数）
  和并发无关。**开了并发回传时说一声**，出表时把那列划掉。
- API 侧的速率限制／订阅限速是另一个天花板，和这里的设置无关；
  真撞上了就是 `model_retry` 变多、墙上时间不降，这时候把并发调回去。

### 中断了怎么续

**原地重跑同一条命令就行**：runner 会扫 `results/main-v6` 下已有的 `*.result.json`，
身份对得上的任务直接跳过（`exp_core/matrix.py` 的 `completed_identities`）。

一个坑：`status = "error"` 也算终态，**重跑不会重试报错的任务**。
所以跑完先看一眼有多少 error：

```bash
.venv/bin/python scripts/handoff.py verify results/main-v6-arms/ours
```

它会打印 `状态: {'completed': N, 'error': M}`。**别用 grep 数 `matrix-summary.jsonl`**：
真实布局是 `results/main-v6-arms/<臂>/rep<N>/<run_config_sha>/`，比想当然的路径多一层，
grep 匹配不到任何文件、输出空，会被误读成"0 个 error"而放行。

`error` 是终态，所以 `run-gaps.json` 不把它算成缺口（没有真正缺文件时那个文件还会被删掉）。
**唯一的重试办法是先删掉那些 `*.result.json` 再重跑。**

要重试就把那些任务的 `*.result.json` 删掉再跑一次。另外 `run-gaps.json` 会记下缺口。

---

## 四、跑完回传什么

三批各打一个包：

```bash
.venv/bin/python scripts/handoff.py results results/main-v6-arms
```

```bash
.venv/bin/python scripts/handoff.py results results/rw-v6-arms
```

```bash
.venv/bin/python scripts/handoff.py results results/ablation-v6-arms
```

三个包合起来**约 100 MB**（实测 169 次运行 0.8 MB，按 21,240 次推）。只打包出表需要的文件
（`*.result.json`、`run.json`、`matrix-summary.jsonl`、`plan.json`、`cases.json`），
**模型原始轨迹（`*.jsonl`）留在他机器上别删**——那是全部体积的 95%
（实测 `results/v4-arms`：125 MB 里 119 MB 是轨迹，出表只读 6.7 MB 的 `*.result.json`），
以后要查某一例再单独取那一例。

回传时顺带说四件事：他用的 commit、有没有开 `--workers`、每批的 error 有几个、
有没有哪条臂没跑完（空跑一遍对一下任务数最快）。

## 五、我这边收到之后

先核对，再出表。核对是逐批做的：

```bash
.venv/bin/python scripts/handoff.py verify results/main-v6-arms --against main-v6-suite.tgz
```

它把每一行结果读回来，看这几项是不是只有一个值、并且和套件对得上：
`code_sha256`、`run_config_sha256`、`model`、**`model_backend`**（同一个
`claude-haiku-5-5` 走不同的 CLI 就不是同一个 agent）、`scheduler_preset` 和
**`scheduler_policy_sha256`**——预设名叫 `unified_team` 不代表策略文件一样，
`results/v4-arms` 里同一个预设名下就混了两份策略（`7312b83` 和 `193e0a7`），
出表时成了两行。顺带报运行数、两条臂都有的 case 数、error 数、触预算数。

**一批里有多条臂时 `run_config_sha256` 本来就不止一个**：`b0` 关了复用提示，
它的运行配置是 `06738d6b`，其余臂是 `34cda3d8`；消融那一批（换了 case 集）是 `750bc458`。
`verify` 报"不唯一"时按这个对一下就行。`handoff.py check` 现在会分批打印三个哈希。

主表（E1）：

```bash
./run smoke-table $(for a in b0 b0p ours; do for r in 0 1 2; do echo --root results/main-v6-arms/$a/rep$r; done; done) --baseline bare
```

**每个臂的每个 `rep` 目录都要传进去，一个都不能少。** 重复标签取的是传进来的那个
根目录的名字（`exp_core/lab/table.py` 的 `repeat_of`），所以传臂目录、或者只传
`rep0`，`repeat_spread` 都算不出来——每一格会打上 `?`（未经验证），三个主指标
一格不剩。只有把 9 个 `<臂>/rep<N>` 全传进去，叶目录名 `rep0/1/2` 在各臂间重名，
才会合成同一个重复标签，`±` 才出得来。12-09 那次事故就是这么来的。

消融表（A／B／RSI／E3）：

```bash
.venv/bin/python scripts/ablation_table.py --set main-v6 --arm ours=results/main-v6-arms/ours --arm no_m1=results/main-v6-arms/no_m1 --arm no_m2=results/main-v6-arms/no_m2 --arm no_m3=results/main-v6-arms/no_m3 --arm no_m4=results/main-v6-arms/no_m4
```

**`--set` 不能省。** 它默认 `smoke-v2`，那 24 例和 main-v6、和 96 例消融集
**零重叠**，于是出来一张格式完整、`0 个共同 case`、数字全是 `0` 的表，
退出码还是 0，不报错。批 ① 用 `--set main-v6`，批 ③ 用 `--set ablation`。

**还有一件要知道：`ablation_table.py` 没有"重复"这一维。** 它把一个 case 的 3 次
重复直接并进同一个列表，不给 `±`、不给 `?`。而实测漂移是 token 17%／轮数 12%／
请求 8%，消融的真实效应常常就在这个量级里。所以 A／B／RSI／E3 的数字别直接报：
按 `rep` 分三次出表、比三个数，确认方向一致再写进论文。

另外批 ① 的 M1 那一行含 combo：`ablation_table.py` 只取 `stores[0]` 归块，
main-v6 里 80 例 combo 的 `stores[0]` 都是 M1。**E3 的对角线结论出自批 ③**
（96 例每例只有一块存储，干净），批 ① 那张表的 M1 行要注明含 combo。
批 ③ 的 96 例只坐在 29 个原任务上，报消融时样本量写 29，不是 96。

出的就是 12-10 冻结的算法：`prompt_tokens`、逐例配对中位数、剔掉触预算和用量不全的例，
每格带上该臂自己的重复间摆动。整条链路已经在 `results/v4-arms` 上演过一遍：
打包 → 解到另一个目录 → 出表，表能正常生成。

套件和 case 本身的核查记录在 [datasets.md](datasets.md) 的"300 例主表"一节，
包括已知的四类旗标（16 例需人工判、23 例无答案判分点、翻页 36 例、复用面 158/300）。
