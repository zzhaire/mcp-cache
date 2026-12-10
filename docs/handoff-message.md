# 可以直接转给师兄的一段话

> 下面这段照发就行，附件是 `mcp-cache-handoff-20261210.tgz`（2.1 MB）。
> 按全量发：24 条臂、23,040 次运行。包里的 `HANDOFF.md` 是给他照着做的一页，
> 这段话只说清"要他做什么、要多久、跑完给我什么"。

---

师兄，想请你帮我跑一批实验——我这边周额度扛不住。

**是什么**：MCP 缓存那篇论文（投 ACL 2027，1 月 4 号 ARR 截稿）的全套对比实验。
24 条臂，分三批，三条命令。合计 23,040 次运行，`workers 1` 大约 1,407 机时，
走 API 按 Haiku 5.5 的价大概 $971。**不用一次跑完**，三批互相独立，分几天都行。

**代码**：`git@github.com:zzhaire/mcp-cache.git`，分支 `relay-and-hit-order`，
commit `d9298bd`。

**附件**那个包，在仓库根目录 `tar -xzf` 一下，九个文件会自己落位。里面是 git 没带的
52 MB 题库——三个改编池、300 例主表的 case 文件、96 例消融集，外加三个原始 benchmark
任务池。后面这三个要紧：每次 `./run` 开头都要验它们的 sha256（空跑也验），少了连
`--dry-run` 都起不来，而且你自己重建的字节不可能一样，所以只能用我这份。

包里有一页 `HANDOFF.md`，准备和命令都在上面，照着走就行；要翻细节看仓库里的
`docs/handoff-main-v6.md`。这里只挑几件最容易踩的说：

1. **先建 venv，Python 要 3.11**，用 `requirements.txt` 装，别用 `pip install -e .`
   （系统自带的旧 python 会死在 `setup.py not found`，报错里看不出是环境问题）。
2. **`configs/environment.local.json` 里 `model_backend` 要写 `"claude"`。**
   示例文件默认是 `"traex"`。我们算 token 用的那个常数是按 Claude CLI 实测的，
   后端不对数就偏，而 token 是三个主指标之一。所以也别自己写脚本调 Messages API。
3. **开跑前核一次**：
   `.venv/bin/python scripts/handoff.py check mcp-cache-handoff-20261210.tgz`，
   `code_sha256` 那行显示 `a4846132bcd24f19`、各行都是 `ok` 就对了。
   代码不一致，跑出来的数没法和我这边的放进同一张表。
4. **再跑个预检**（6 次运行，约 25 分钟），确认 AppWorld 和 τ² 真的通了再开正式的。
   命令在 `HANDOFF.md`。
5. **命令照抄，别加参数**，也别改 `--repeats 3`。臂的定义都写在脚本里，
   命令行再给一次就盖掉了，那就是另一次实验；三次重复是用来量同一条臂自己的波动的，
   没有它所有数字都要标成"未经验证"。
6. **第二批的 profile 是 `smoke` 不是 `full`，这是故意的**，别改成 full
   （那四条相关工作的臂是部分适配，正式跑的门禁会拒掉）。
7. **`--workers` 定了就别再改。** 它进任务身份，跑了一半改一次等于换个结果目录，
   续跑一条都接不上、已经跑完的全部重跑一遍。

**赶时间就并行。** `--workers` 不是天花板，真上限是 `configs/environment.local.json`
里的 `model_concurrency`（默认 8，按整台机器算、跨进程共享），所以三批同时开三个终端
也还是只有 8 个模型调用在飞。把它调大、`--workers` 跟着调大就行。大概的账：

| 配法 | 墙上时间 |
|---|---|
| 一台 `--workers 8`（默认） | ≈ 176 h（7.3 天） |
| 一台 `model_concurrency 16` + `--workers 16` | ≈ 88 h |
| 两台各 8 | ≈ 88 h |
| 四台各 8，或两台各 16 | ≈ 44 h（1.8 天） |

多台就按 `--arms` 把第一批的 20 条臂切开，每台一份。每台机器有自己的锁池，所以台数是
线性的。开并发不影响三个主指标（token、请求数、思考轮数），只会污染"时间"那一列——
**开了的话回传时说一声**，我出表时把那列划掉。

**跑完给我**：三个结果包，打包命令在 `HANDOFF.md`，加起来约 100 MB。
**原始轨迹（那十几 GB 的 `.jsonl`）先留在你机器上别删**，以后要查某一条 case 再单独取。

顺便告我三件事：**你用的 commit、有没有开 `--workers`／`model_concurrency`、每批有几个
`error`**。最后一件要紧——`error` 是终态，重跑不会自动重试，所以跑完看一眼；
数它用 `.venv/bin/python scripts/handoff.py verify <结果目录>`，它会打印
`状态: {'completed': N, 'error': M}`。

麻烦你了，有起不来的地方随时找我。
