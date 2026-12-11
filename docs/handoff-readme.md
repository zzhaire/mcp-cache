# 这个包是干什么的

这是 MCP 缓存那篇论文的实验包。要跑的是 **23,040 次运行，分三批，三条命令**。

不用一次跑完——三批互相独立，可以分几天；中断了原地重跑同一条命令就接着跑，
已经跑完的会自动跳过。

下面这页够你开跑。要翻细节看仓库里的 `docs/handoff-main-v6.md`。

## 一、准备

```bash
git clone git@github.com:zzhaire/mcp-cache.git
cd mcp-cache && git checkout relay-and-hit-order
```

然后五件事：

1. **建 venv 装依赖，Python 要 3.11。** 下面所有命令都写成 `.venv/bin/python`，就是指它。
   少了这步最先炸在 `No module named 'requests'`，报错里看不出是环境问题。
   用系统自带的旧 python（比如 3.9）会先炸在
   `File "setup.py" or "setup.cfg" not found`——所以别用 `-e .`，直接装 requirements：

```bash
python3.11 -m venv .venv && .venv/bin/pip install -U pip && .venv/bin/pip install -r requirements.txt
```

2. **把这个包里的 `data/` 复制进仓库的 `data/`**（在仓库根目录
   `tar -xzf` 这个包就行，九个文件会自己落位）。git 里没带这 52 MB。
   其中三个 `*-tasks.json` 是原始 benchmark 任务池，**每次 `./run` 开头都要验它们的
   sha256**（空跑也验），少了连 `--dry-run` 都起不来；你自己重建的字节不可能一样，
   所以只能用这份。
3. **装 AppWorld 和 tau2-bench**，真装上，不只是建题用——跑的时候要读它们的数据、
   用它们各自的 Python 起 worker。新机器最容易卡在这一步。
4. **写 `configs/environment.local.json`**，模板在 `docs/handoff-main-v6.md` 第一节。
   里面 `model_backend` 要是 `"claude"`——示例文件默认的是 `"traex"`，而我们算 token
   用的那个常数是按 Claude CLI 实测的，后端不对数就偏。
5. **核对一下**，确认你手上和我手上是同一份东西（直接读包，不用先解开）：

```bash
.venv/bin/python scripts/handoff.py check mcp-cache-handoff-20261211.tgz
```

`code_sha256` 那行显示 `a4846132bcd24f19`、各行都是 `ok` 就对了。代码不一致，
跑出来的数没法和我这边的放进同一张表。

**再跑个预检**（6 次运行，约 25 分钟），确认 AppWorld 和 τ² 真的通了再跑正式的：

```bash
./run full --config configs/full-v6.json --cases recon-appworld-6bdbc26_1-combo --cases recon-bfcl-167-combo --cases recon-tau2-10-combo --repeats 1 --results-root results/preflight
```

## 二、跑

**先去掉 `--live` 空跑一遍**，只排计划不花额度，三批应当分别是 20 臂 / 18,000 次、
4 臂 / 3,600 次、5 臂 / 1,440 次。数对上了再加 `--live` 真跑。

```bash
.venv/bin/python scripts/arm_sweep.py --config configs/full-v6.json --all --repeats 3 --arms b0,b0p,b5_mehan,ours,ours_ttl8,cache_only_plain,disclose_only_plain,cache_only,disclose_only,disclose_all,disclose_all_budget,disclose_all_ttl8,disclose_all_budget_ttl8,covered,srvcache,no_rsi,no_m1,no_m2,no_m3,no_m4 --results-prefix results/main-v6-arms --live
```

```bash
.venv/bin/python scripts/arm_sweep.py --config configs/rw-v6.json --all --repeats 3 --arms b1_openai,b2_fastmcp,b3_gateway,b4_merchant --results-prefix results/rw-v6-arms --live
```

```bash
.venv/bin/python scripts/arm_sweep.py --config configs/full-v6-ablation.json --all --repeats 3 --arms ours,no_m1,no_m2,no_m3,no_m4 --results-prefix results/ablation-v6-arms --live
```

五件别踩的：

- **用仓库自带的 CLI 后端。** 想按 API 计费没问题，设 `ANTHROPIC_API_KEY` 就行，
  后端还是 CLI。但别自己写脚本调 Messages API——我们算 token 时有个 CLI 专属的常数，
  换成裸 API 就对不上，而 token 是三个主指标之一。
- **命令照抄，别加参数**（`--scheduler`、`--methods`、`--max-steps`、`--ours-policy-file`）。
  臂的定义都写在脚本里，命令行再给一次就盖掉了，那就是另一次实验。
- **`--repeats 3` 别改成 1。** 三次重复是用来量同一条臂自己的波动的，没有它所有数字
  都要标成"未经验证"。
- **跑的时候别改代码。** 任务身份里带代码哈希，中途改了后面的任务会换个身份从头跑。
- **`--workers` 定了就别再改。** 它和种子、`--reuse-hint` 一起进 `run_config_sha256`，
  而结果就落在以这个哈希命名的目录里。跑了一半把 8 改成 16，等于换了个目录，
  续跑一条都接不上、已经跑完的全部重跑一遍。要调先想好，一次定下来。

还有一件：**第二批的 profile 是 `smoke` 不是 `full`，这是故意的**，别改成 full
（原因在 `docs/handoff-main-v6.md`，一句话：那四条相关工作的臂是部分适配，正式跑的门禁会拒掉）。

## 三、跑完给我

```bash
.venv/bin/python scripts/handoff.py results results/main-v6-arms
```

```bash
.venv/bin/python scripts/handoff.py results results/rw-v6-arms
```

```bash
.venv/bin/python scripts/handoff.py results results/ablation-v6-arms
```

三个包加起来约 100 MB，发回来就行。**原始轨迹（那十几 GB 的 `.jsonl`）先留在你机器上
别删**，以后要查某一条 case 再单独取。

顺便告我三件事：**你用的 commit、有没有开 `--workers`、每批有几个 error**。
（error 不会自动重试，所以跑完看一眼。）

## 规模，心里有个数

- 23,040 次运行，`workers 1` 约 1,407 机时。
- 走 API 大概 **$971**（按 Haiku 5.5 列表价和我这边实测的 token 量算）。
- 开并发不影响三个主指标（token、请求数、思考轮数），只会污染"时间"那一列——
  **开了的话回传时说一声**，我出表时把那列划掉。

**赶时间的话并行跑**，`--workers` 不是天花板：真正的上限是
`configs/environment.local.json` 里的 `model_concurrency`（**默认 8，按整台机器算、
跨进程共享**），所以 `--workers 16` 或者三批同时开三个终端都还是只有 8 个模型调用在飞。
把它调大、`--workers` 跟着调大就行。大概的账：

| 配法 | 墙上时间 |
|---|---|
| 一台 `--workers 8`（默认） | ≈ 176 h（7.3 天） |
| 一台 `model_concurrency 16` + `--workers 16` | ≈ 88 h |
| 两台各 8 | ≈ 88 h |
| 四台各 8，或两台各 16 | ≈ 44 h（1.8 天） |

多台机器就按臂切：批 ① 的 20 条臂拆成几份 `--arms`，每台一份，
`--results-prefix` 用同一个名字也没事（每条臂自己一个子目录，回传时合起来）。
每台机器有自己的锁池，所以台数是线性的。

实在排不开这个量，`docs/handoff-main-v6.md` 第三节最后给了两档缩减方案。真要砍，
先砍 A／B 两组里带 `ttl8` 的那四条臂，它们只有复现我们 12-09 那张组合表时才要。

有问题随时问我。
