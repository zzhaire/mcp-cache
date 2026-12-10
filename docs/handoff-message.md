# 可以直接转给师兄的一段话

> 下面这段照发就行；附件是 `main-v6-suite.tgz`（2.1 MB）。
> 按全量发（24 条臂、23,040 次）。最后一节仍留着两档缩减方案，
> 是给他那边实在排不开时用的退路，不是让他先挑。

---

师兄，麻烦你帮跑的那套实验，东西都齐了，想请你跑全量。先把规模说清：

**23,040 次运行**（论文要的 24 条对比臂：主表 + 相关工作对比 + 六组消融，分三批），
`workers 1` 约 1,407 机时；**并行能压到 44 小时左右**（怎么配见下面"时间和钱"那节）；
走 API 大概 **$971**，走订阅额度约两桶半周额度。

**不用一次跑完**，三批是独立的三条命令，可以分几天、按批来；
断了原地重跑同一条命令就接着跑。要是你那边实在排不开这个量，最后一节有两档缩减方案
（最省的一档 3,600 次 / 约 $160，先把主表那张图定下来），但能跑全量最好——
消融和相关工作对比缺了，论文里那几张表就空着。

**代码**：`git@github.com:zzhaire/mcp-cache.git`，分支 `relay-and-hit-order` 的最新
commit。拉下来之后跑一次 `.venv/bin/python scripts/handoff.py check main-v6-suite.tgz`，
`code_sha256` 那行显示 `1731f33c2f6bc9f4` 且是 `ok` 就对了——运行记录里的 `code_sha256`
是整份代码的哈希，代码不一致跑出来的数就没法和我这边的放进同一张表。
它还会分三批打印各自的 `run_config_sha256`（`34cda3d8`、`34cda3d8`、`750bc458`）。

**附件 `main-v6-suite.tgz`**（2.1 MB）在仓库根目录解开（`tar -xzf main-v6-suite.tgz`）。
里面是 git 没带的那 52 MB 题库（AppWorld / BFCL / τ² 三个改编池）、300 例主表的 case 文件、
还有 96 例的消融集。你那边自己重建也能生成，但重建读的是你那份 benchmark，
版本差一点 case 就不一样了，所以直接给你打包好的。

**一定要先看这个**：[docs/handoff-main-v6.md](handoff-main-v6.md)（仓库里），
里面写了你那边要装什么、开跑前的三步核对、三批的正式命令、要多久花多少钱、跑完回传什么。

## 三条命令（一批一条，顺序无所谓）

```
.venv/bin/python scripts/arm_sweep.py --config configs/full-v6.json --all --repeats 3 --arms b0,b0p,b5_mehan,ours,ours_ttl8,cache_only_plain,disclose_only_plain,cache_only,disclose_only,disclose_all,disclose_all_budget,disclose_all_ttl8,disclose_all_budget_ttl8,covered,srvcache,no_rsi,no_m1,no_m2,no_m3,no_m4 --results-prefix results/main-v6-arms --live
```

```
.venv/bin/python scripts/arm_sweep.py --config configs/rw-v6.json --all --repeats 3 --arms b1_openai,b2_fastmcp,b3_gateway,b4_merchant --results-prefix results/rw-v6-arms --live
```

```
.venv/bin/python scripts/arm_sweep.py --config configs/full-v6-ablation.json --all --repeats 3 --arms ours,no_m1,no_m2,no_m3,no_m4 --results-prefix results/ablation-v6-arms --live
```

**去掉 `--live` 就是空跑**，只排计划不花额度，会打出每条臂的任务数和策略哈希。
三批应当分别是 20 臂 / 18,000 次、4 臂 / 3,600 次、5 臂 / 1,440 次——**先空跑对一遍数**。

## 四件最容易踩的事

**1. 用 `claude` CLI，别自己写脚本调 API。** 想用 API 计费完全可以——设
`ANTHROPIC_API_KEY` 就行，后端照样是 CLI，我这边能对上。但如果是自己直接调
Messages API，结果就不能和我已有的数据并排放了：我们的 token 口径里有个常数 1180，
是那个 CLI 每轮重读的缓存前缀的实测长度，换成裸 API 这个常数就不成立，而 token 是
三个主指标之一。环境配置模板在文档里（`configs/environment.local.json`）。

**2. AppWorld 和 tau2-bench 要真装上**，不只是建题用——跑的时候要读 AppWorld 的
`data/api_docs/`，还要用它们各自的 Python 起 worker。这是最容易在新机器上卡住的地方，
所以文档里给了个三数据集各一例的预检（6 次运行、约 25 分钟），**先跑预检再跑正式的**。

**3. 第二批的 profile 是 `smoke` 不是 `full`，这是故意的。** 相关工作那四条臂
（OpenAI SDK、FastMCP、MCP Gateway、Merchant）在我们这儿的复现状态是"部分适配"，
`./run full` 有一道门会直接拒掉它们，报
`formal baseline reproduction pending: openai, fastmcp, gateway, merchant`。
那道门是对的，别去改状态位绕过它；`configs/rw-v6.json` 走 smoke 这条路，
跑的还是主表同一批 300 例，运行配置哈希也一样，能和主表的臂按 case 配对。

**4. 命令照抄，别加参数。** `--results-prefix` 必须显式给（不给会和别的版本混到
同一个目录，事后分不开）；`--scheduler`、`--max-steps`、`--methods`、`--ours-policy-file`
都别自己传，臂的定义都写在 `scripts/arm_sweep.py` 里，命令行再给一次就盖掉了。
`--repeats 3` 也别改成 1——三次重复是用来量运行间波动的，没有它所有数字都要标成
"未经验证"（我们实测同一条臂在两次重复之间能摆 9–16 个点）。

## 时间和钱

| | 运行数 | 机时（`workers 1`） | 走 API | 周额度 |
|---|---|---|---|---|
| **全套三批（想请你跑这个）** | **23,040** | **1,407** | **≈ $971** | ≈ 2.4 桶 |
| 消融挪到 96 例集（臂一条不少） | 12,996 | 832 | ≈ $551 | ≈ 1.4 桶 |
| 只先跑主表四条臂 | 3,600 | 236 | ≈ $160 | ≈ 0.4 桶 |

- **赶时间就并行。** `--workers` 不是天花板，真上限是 `configs/environment.local.json` 里的
  `model_concurrency`（默认 8，按整台机器算、跨进程共享）。一台 `--workers 8` 约 176 小时；
  把 `model_concurrency` 调到 16 再 `--workers 16`，或者换两台，约 88 小时；四台各 8 约 44 小时。
  多台就按 `--arms` 把批 ① 的 20 条臂切开，每台一份。
  三个主指标（token、请求数、思考轮数）和并发无关，只有"时间"那一列会被污染——
  **你要是开了并发，回传时说一声**，我出表时把那列划掉。
- 钱是按 Haiku 5.5 列表价和我这边实测的 token 量算的，提示超 100K 的那部分会贵 5 倍，
  所以往上留 15–20% 余量更稳。
- **断了就原地重跑同一条命令**，已经跑完的会自动跳过。但报错的任务不会自动重试，
  跑完麻烦看一眼每批有多少 error（文档里有命令），有的话告我。
- 表里后两行是退路、不是选项，实在排不开再说，具体 `--arms` 怎么改见文档第三节最后一段。
  真要砍，先砍 A／B 两组里带 `ttl8` 的那四条——它们只有复现我们 12-09 那张组合表时才要。

## 跑完怎么给我

三批各打一个包：

```
.venv/bin/python scripts/handoff.py results results/main-v6-arms
.venv/bin/python scripts/handoff.py results results/rw-v6-arms
.venv/bin/python scripts/handoff.py results results/ablation-v6-arms
```

三个加起来约 100 MB，只含出表要的文件。**模型原始轨迹（那十几 GB 的 `.jsonl`）留在你
机器上先别删**，以后要查某一条 case 再单独取。

回传时顺便告我四件事：你用的 commit、有没有开 `--workers`、每批 error 有几个、
有没有哪条臂没跑完。

另外两条自查，跑之前顺手看一眼都是干净的：`./run freeze --check` 应该报
`frozen algorithm unchanged`，`PYTHONPATH=. .venv/bin/python -m unittest discover -s tests`
应该是 629 个测试、只有 `test_scientist_adapter` 一个报错（那是 `ai_scientist` 这个包没装，
和跑表无关）。
