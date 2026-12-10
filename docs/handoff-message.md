# 可以直接转给师兄的一段话

> 下面这段照发就行；附件是 `main-v6-suite.tgz`（2.0 MB）。

---

师兄，麻烦你帮跑的那张主表，东西都齐了：

**代码**：`git@github.com:zzhaire/mcp-cache.git`，分支 `relay-and-hit-order` 的最新
commit。拉下来之后跑一次 `.venv/bin/python scripts/handoff.py check main-v6-suite.tgz`，
`code_sha256` 那行显示 `1731f33c2f6bc9f4` 且是 `ok` 就对了——运行记录里的 `code_sha256`
是整份代码的哈希，代码不一致跑出来的数就没法和我这边的放进同一张表。

**附件 `main-v6-suite.tgz`**（2.0 MB）在仓库根目录解开（`tar -xzf main-v6-suite.tgz`）。
里面是 git 没带的那 52 MB 题库（AppWorld / BFCL / τ² 三个改编池）和 300 例的 case 文件。
你那边自己重建也能生成，但重建读的是你那份 benchmark，版本差一点 case 就不一样了，
所以直接给你打包好的。

**一定要先看这个**：[docs/handoff-main-v6.md](handoff-main-v6.md)（仓库里），
里面写了你那边要装什么、开跑前的三步核对、正式命令、要多久花多少钱、跑完回传什么。

## 三件最容易踩的事

**1. 用 `claude` CLI，别自己写脚本调 API。** 想用 API 计费完全可以——设
`ANTHROPIC_API_KEY` 就行，后端照样是 CLI，我这边能对上。但如果是自己直接调
Messages API，结果就不能和我已有的数据并排放了：我们的 token 口径里有个常数 1180，
是那个 CLI 每轮重读的缓存前缀的实测长度，换成裸 API 这个常数就不成立，而 token 是
三个主指标之一。环境配置模板在文档里（`configs/environment.local.json`）。

**2. AppWorld 和 tau2-bench 要真装上**，不只是建题用——跑的时候要读 AppWorld 的
`data/api_docs/`，还要用它们各自的 Python 起 worker。这是最容易在新机器上卡住的地方，
所以文档里给了个三数据集各一例的预检（6 次运行、约 25 分钟），**先跑预检再跑正式的**。

**3. 命令照抄，别加参数。**

```
./run full --config configs/full-v6.json --results-root results/main-v6
```

`--results-root` 必须显式给（不给会和别的版本混到同一个目录，事后分不开）；
`--scheduler`、`--max-steps`、`--methods` 都别传，配置文件里已经写死了，命令行一给
就盖掉它，那就是另一次实验了。`repeats` 也别改成 1——三次重复是用来量运行间波动的，
没有它所有数字都要标成"未经验证"。

## 规模，先确认你那边够

**1800 次运行**（300 例 × 两条臂 × 3 次重复），模型 `claude-haiku-5-5`：

- **时间**：配置里 `workers: 1`，照这个跑约 119 机时（快 5 天）。
  可以 `--workers 4`（约 30 小时）或 `--workers 8`（约 15 小时），
  三个主指标和并发无关，只有"时间"那一列会被污染——**你要是开了并发，回传时说一声。**
- **钱**：走 API 大概 **80–110 美元**（按 Haiku 5.5 列表价和我这边实测的 token 量算）。
  走订阅额度大约是**半桶周额度**，而且五小时窗口会被打满、中途会限速。
- **断了就原地重跑同一条命令**，已经跑完的会自动跳过。但报错的任务不会自动重试，
  跑完麻烦看一眼有多少 error（文档里有命令），有的话告我。

## 跑完怎么给我

```
.venv/bin/python scripts/handoff.py results results/main-v6
```

打出来约 10 MB，只含出表要的文件。**模型原始轨迹（那 1 GB 多的 `.jsonl`）留在你机器上
先别删**，以后要查某一条 case 再单独取。

回传时顺便告我三件事：你用的 commit、有没有开 `--workers`、error 有几个。

另外两条自查，跑之前顺手看一眼都是干净的：`./run freeze --check` 应该报
`frozen algorithm unchanged`（冻结清单 12-10 重记过，这 300 例和你要跑的那套代码都在里面了），
`PYTHONPATH=. .venv/bin/python -m unittest discover -s tests` 应该是 627 个测试、
只有 `test_scientist_adapter` 一个报错（那是 `ai_scientist` 这个包没装，和跑表无关）。
