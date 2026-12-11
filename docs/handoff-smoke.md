# 冒烟：换一个模型，先把 24 条臂都跑一遍

这个包是正式跑之前的那一步。全量那批跑在 Claude Haiku 5.5 上；现在要换模型，
换之前得先确认两件事，而这两件都只能靠真跑：

1. **24 条臂在这个模型上都能跑完。** 不同的 CLI 返回格式不一样，工具调用、JSON
   schema、思考档位都可能不接受，而全量一条臂就是 900 次运行——跑到第三条臂才发现
   格式不对，钱已经花了。
2. **这个模型每轮重发多长的提示前缀。** 我们算 token 的公式里有一个常数
   （`exp_core/runner.py` 的 `PROMPT_CACHE_FLOOR = 1180`），它是按 Claude CLI 的
   Haiku 5.5 实测出来的，**换模型、换 CLI 都会变**。而 token 是三个主指标之一。
   冒烟跑完我按结果行里的 `prompt_cache_floor_observed` 重新定标——所以这一批的
   意义不在"数好不好看"，在**把那个常数量准**。

规模：**24 条臂 × 18 例 × 1 次 = 432 次运行**，`workers 1` 大约 24 机时。
按 Haiku 的价不到 $20；换成 Opus 这类贵的模型要按比例往上算，先跑一条臂看看单价
再决定要不要铺满也行（`--arms ours`，18 次运行）。

**跑哪个模型你定，而且可以等装好环境之后再定。** 包里九个候选都算好了哈希
（第一步会列出来）：Claude 五个（opus 5.5 / sonnet 5.5 / haiku 5.5 / haiku 4.5 /
fable 5.2）、Codex 三个（gpt-6-sol / luna / astra）、还有 `traex` 那边的
DeepSeek-V4.1-Flash——我们 v1、v2 那批就是跑在它上面的，留着是为了跟原来的数直接比。
列表外的也能跑，见下面第 4 步。

要是跑得顺、额度也够，多跑一个更好——我这边正好能看出同一批臂在不同模型上一不一致。

## 一、准备

和全量那批完全一样，而且**如果你已经按全量那个包准备过，这一步整个可以跳过**——
`data/` 下的九个文件是同一份（同样的 sha256）。第一次准备的话：

```bash
git clone git@github.com:zzhaire/mcp-cache.git
cd mcp-cache && git checkout relay-and-hit-order
python3.11 -m venv .venv && .venv/bin/pip install -U pip && .venv/bin/pip install -r requirements.txt
```

然后：

1. **在仓库根目录 `tar -xzf` 这个包**，九个 `data/` 文件自己落位。
   其中三个 `*-tasks.json` 是原始 benchmark 任务池，每次 `./run` 开头都验它们的
   sha256（空跑也验），少了连 `--dry-run` 都起不来。
2. **装 AppWorld 和 tau2-bench**，真装上——跑的时候要读它们的数据、用它们各自的
   Python 起 worker。新机器最容易卡在这一步。
3. **写 `configs/environment.local.json`**，模板在 `docs/handoff-main-v6.md` 第一节。
   这一批要紧的是 CLI 那几行：`claude_cli`、`codex_cli`、`model_cli` 各指向对应的
   可执行文件，`model_backend` 写你这次要用的那个。
4. **核对**（直接读包，不用先解开）。先不带模型跑一次，它会把这个包支持的模型
   列出来：

```bash
.venv/bin/python scripts/handoff.py check mcp-cache-smoke.tgz
```

**模型由你选**——哪个账号额度宽裕、哪个 CLI 你装好了就用哪个。选定之后再核一次，
这次带上模型（`gpt-*` 的要加 `--backend codex`，DeepSeek 要加 `--backend traex`）：

```bash
.venv/bin/python scripts/handoff.py check mcp-cache-smoke.tgz --model claude-opus-5-5 --backend claude
```

两次都要跑：**第一次核的是题库和代码**（和模型无关），**第二次核的是
`run_config_sha256`**。模型名进那个哈希，所以每个模型一个值，包里六个都算好了。
第二次打出 `套件一致，可以开跑。` 才继续——第一次那句只说了一半。

**列表外的模型也能跑**，不用等我重打包：照样 `--model` 传进来，它会说"这个模型我这边
没预先算过哈希"，然后把这台机器算出的 `run_config` 打出来。**把那一行连结果一起发回来**
就行，我照它对齐。`code_sha256` 和题库照常是核过的，所以这条路不比菜单里的差，
只是多一步回传。

## 一点五、要跑 DeepSeek 的话

DeepSeek-V4.1-Flash 走的是 `traex` 后端，而 `traex` 不是每台机器上都有。
**没有它也能跑**：`scripts/deepseek_cli.py` 就是站在它位置上的那个程序——框架从来不调
模型 API，它是起一个 CLI 子进程，所以只要有程序按那套参数应答就行。

```bash
export DEEPSEEK_API_KEY=...            # 必填
export DEEPSEEK_BASE_URL=https://api.deepseek.com   # 默认就是这个，可不填
export DEEPSEEK_MODEL_ID=deepseek-chat # 端点自己的模型 id 和我们的标签不一样时才填
```

然后把 `configs/environment.local.json` 里的 `model_cli` 指到它的**绝对路径**：

```json
"model_cli": "/你的/路径/mcp-cache/scripts/deepseek_cli.py"
```

`model_backend` **不用改**——`arm_sweep.py --backend traex` 会按次用环境变量指定，
所以你那边本来跑 claude 的配置不受影响。

两件要知道的：

- **它不改 `code_sha256`。** 那个哈希只盖 `run`、`pyproject.toml` 和
  `exp_core`／`related_work`／`ours`／`data` 下的 `.py`，不含 `scripts/`。所以这个脚本
  和 `traex` 一样是"外部程序"，哈希、冻结、口径全不动——这也是我没把它写成第四个后端的
  原因，那样会动 `code_sha256`，已有的结果就全不能互比了。
- **它的缓存前缀不等于 `traex` 的。** 量出来的那个常数是这个脚本的。冒烟本来就是来量这个
  常数的，所以没问题，但**回传时说一句数据是走这个脚本跑的**——因为 `backend` 不进
  `run_config_sha256`（DeepSeek 走三个后端算出来都是 `6188c9a7`），哈希区分不出来，
  只有结果行里的 `model_backend` 记着。

## 二、跑

一条命令，24 条臂都在里面。`--model` 和 `--backend` 填你上一步选定、
**而且 `check` 核过**的那一对，`results-prefix` 里也带上模型名，方便以后分辨：

```bash
.venv/bin/python scripts/arm_sweep.py --config configs/smoke-v6.json --all --repeats 1 --arms b0,b0p,b1_openai,b2_fastmcp,b3_gateway,b4_merchant,b5_mehan,ours,ours_ttl8,cache_only_plain,disclose_only_plain,cache_only,disclose_only,disclose_all,disclose_all_budget,disclose_all_ttl8,disclose_all_budget_ttl8,covered,srvcache,no_rsi,no_m1,no_m2,no_m3,no_m4 --model <模型名> --backend <后端> --results-prefix results/smoke-<模型名> --live
```

**先去掉 `--live` 空跑一遍**，应该是 `24 臂，合计 432 次运行，全部通过`。
有哪条臂打 `✗`，它下面那行 `↳` 就是原因，把那行发我，别自己改参数绕过去。

几件别踩的：

- **`--repeats 1` 就够。** 冒烟不量波动，量的是"能不能跑"和那个前缀常数。
- **`--model` 和 `--backend` 一旦开跑就别再换。** 它们进 `run_config`，中途换等于
  另一次冒烟，两半数据接不起来。要跑第二个模型就重新开一个 `--results-prefix`，
  从 `check --model` 那一步重走。
- **`--workers` 定了别再改**（它也进任务身份，中途改等于换个结果目录，续跑接不上）。
  要快就调 `configs/environment.local.json` 里的 `model_concurrency`，
  `--workers` 跟着调，一次定下来。
- **别自己写脚本调 Messages API。** 必须走 CLI——那个 token 常数就是 CLI 的行为，
  裸 API 没有这一截，数直接废。

## 三、跑完给我

```bash
.venv/bin/python scripts/handoff.py results results/smoke-<模型名>
```

大概几 MB。顺便看一眼这三件，有问题的话比把包发我更要紧：

1. **24 条臂是不是都有结果**（`results/smoke-<模型名>/` 下该有 24 个子目录）。
2. **error 数**：`.venv/bin/python scripts/handoff.py verify results/smoke-<模型名>/ours`，
   它会打 `状态: {'completed': N, 'error': M}`。`error` 是终态，重跑不会自动重试，
   要重试得先把那些 `*.result.json` 删掉。
3. **那个前缀常数**，一行命令：

```bash
PYTHONPATH=. .venv/bin/python -c "import json,glob;rows=[json.load(open(p)) for p in glob.glob('results/smoke-*/**/*.result.json',recursive=True)];v=[r.get('prompt_cache_floor_observed') for r in rows if r.get('prompt_cache_floor_observed')];print('观测到的前缀长度：', min(v), '~', max(v), ' 共', len(v), '次')"
```

**这个数不在 1180 附近就告我一声**，别当成出错——那正是这一批要量的东西，
我拿它重新定标，然后才能开全量。

有起不来的地方随时找我。
