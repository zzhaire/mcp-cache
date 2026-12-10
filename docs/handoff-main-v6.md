# 把 300 例主表交给另一台机器跑（2026-12-10）

要跑的就是一条命令，别的都是为了保证"他跑出来的数能和我们的放进同一张表"。

```bash
./run full --config configs/full-v6.json --results-root results/main-v6
```

规模：**300 例 × 2 条臂（bare、ours）× 3 次重复 = 1800 次运行**，模型 `claude-haiku-5-5`，
步数预算按参考解给（`max_steps: "reference"`，实际落在 16–46 步，中位 25 步；
两条臂同一例拿到的预算完全一样）。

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

## 二、开跑前的三步核对（都不花额度）

```bash
.venv/bin/python scripts/handoff.py check main-v6-suite.tgz
```

五个文件加两个哈希全是 `ok` 才继续。**为什么非要这一步**：运行记录里的 `suite_sha256`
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

## 三、正式跑

```bash
./run full --config configs/full-v6.json --results-root results/main-v6
```

四件必须注意的：

1. **`--results-root` 一定要显式给。** `full-v2`…`full-v6` 默认全落到 `results/full/rep*`，
   套件换了指纹认不出来，两套不同的 case 混进一个目录事后分不开。
2. **别传 `--scheduler`、`--ours-policy-file`、`--max-steps`、`--methods`。** 配置文件里已经
   写死了 `unified_team` 和按参考解给的预算；命令行一给就盖掉它，那就是另一次实验了。
3. **`repeats` 不要改成 1。** 三次重复是用来量"同一条臂自己的摆动"的，没有它，
   出表时所有数字都会标成"未经验证"（12-09 就是这么报错过一次）。
4. **跑的时候别动代码。** 任务身份是 `(case_id, 臂, policy_sha256, code_sha256,
   run_config_sha256)`，中途改代码会让后面的任务换个身份从头跑。
   `code_sha256` 算的是 `run`、`pyproject.toml`、`exp_core/` `ours/` `related_work/` `data/`
   下所有 `.py`，加上 `exp_core/contracts/*.json` 和 `ours/*.schema.json`
   （`exp_core/runner.py:52`）——**`data/` 下的 .py 也在里面**，所以 12-10 给 AppWorld 补措辞
   那几行是算进身份的。`docs/`、`tests/`、`scripts/` 不在里面，跑的时候改这些没关系。

### 要多久、吃多少额度

按我们已有的 2935 次真实运行量出来的：

| | bare | ours |
|---|---|---|
| 单次用时 中位 / 均值 | 249 s / 265 s | 195 s / 213 s |
| 90 分位 / 最长 | 423 s / 948 s | 343 s / 736 s |

- **`workers: 1`（配置里的默认）：约 119 机时**，接近 5 天不间断。
- 他可以 `--workers 4`（约 30 小时）或 `--workers 8`（约 15 小时）。
  三个主指标（token、请求数、思考轮数）都和并发无关；只有次要指标"时间(s)"那一列
  会因为互相抢资源而变得不可比，**如果他开了并发，回传时说一声**，出表时我把那列划掉。
花费看他怎么计费：

- **API key 计费：约 80–110 美元。** 按实测 token 量乘 Haiku 5.5 列表价
  （提示 ≤100K 档：输入 $0.10/M、输出 $0.50/M、缓存读约 $0.01/M）：
  未命中输入 562M ≈ \$56，缓存读 498M ≈ \$5，输出 34M ≈ \$17，**合计约 78 美元**。
  往上留点余量的原因：每次调用的提示中位 28.8K、90 分位 43.6K，但 **2.9% 的运行平均提示
  超过 50K**，末轮约为平均的两倍，这些运行的最后几轮会跨到 100K 以上那一档
  （输入 $0.50/M、输出 $2.50/M，贵 5 倍）。
- **订阅额度计费：约 45 个百分点的周额度**（实测 0.025 个百分点/次 × 1800，上界——
  测的那段时间还有别的实验在吃）。**这是半桶周额度，`five_hour` 窗口也会被打满，
  中途可能被限速**；API key 没有这个问题，所以他要是有 API 额度，走 API 更省事。

### 中断了怎么续

**原地重跑同一条命令就行**：runner 会扫 `results/main-v6` 下已有的 `*.result.json`，
身份对得上的任务直接跳过（`exp_core/matrix.py` 的 `completed_identities`）。

一个坑：`status = "error"` 也算终态，**重跑不会重试报错的任务**。
所以跑完先看一眼有多少 error：

```bash
grep -c '"status": "error"' results/main-v6/rep*/*/*/matrix-summary.jsonl
```

要重试就把那些任务的 `*.result.json` 删掉再跑一次。另外 `run-gaps.json` 会记下缺口。

---

## 四、跑完回传什么

```bash
.venv/bin/python scripts/handoff.py results results/main-v6
```

打出 `main-v6-results.tgz`，**约 10 MB**。只打包出表需要的文件
（`*.result.json`、`run.json`、`matrix-summary.jsonl`、`plan.json`、`cases.json`），
**模型原始轨迹（`*.jsonl`）留在他机器上别删**——那是全部体积的 95%
（实测 `results/v4-arms`：125 MB 里 119 MB 是轨迹，出表只读 6.7 MB 的 `*.result.json`），
以后要查某一例再单独取那一例。

回传时顺带说三件事：他用的 commit、有没有开 `--workers`、error 有几个。

## 五、我这边收到之后

先核对，再出表：

```bash
.venv/bin/python scripts/handoff.py verify results/main-v6 --against main-v6-suite.tgz
```

它把每一行结果读回来，看这几项是不是只有一个值、并且和套件对得上：
`code_sha256`、`run_config_sha256`、`model`、**`model_backend`**（同一个
`claude-haiku-5-5` 走不同的 CLI 就不是同一个 agent）、`scheduler_preset` 和
**`scheduler_policy_sha256`**——预设名叫 `unified_team` 不代表策略文件一样，
`results/v4-arms` 里同一个预设名下就混了两份策略（`7312b83` 和 `193e0a7`），
出表时成了两行。顺带报运行数、两条臂都有的 case 数、error 数、触预算数。

```bash
./run smoke-table --root results/main-v6/rep0 --root results/main-v6/rep1 --root results/main-v6/rep2 --baseline bare
```

出的就是主表（12-10 冻结的算法：`prompt_tokens`、逐例配对中位数、剔掉触预算和用量不全的例，
每格带上该臂自己的重复间摆动）。整条链路已经在 `results/v4-arms` 上演过一遍：
打包 → 解到另一个目录 → 出表，表能正常生成。

套件和 case 本身的核查记录在 [datasets.md](datasets.md) 的"300 例主表"一节，
包括已知的四类旗标（16 例需人工判、23 例无答案判分点、翻页 36 例、复用面 158/300）。
