"""Run every comparison arm the paper needs over a small case subset (2026-12-10).

The arms come from the experiment plan: the six baselines and Ours (E1), the
cache/disclose split and full disclosure the 2026-12-09 review asked for (A, B),
the RSI split, and the four store ablations (E3). Each arm is one ``./run``
invocation with its own results root, so ``scripts/ablation_table.py`` and
``exp_core.report`` can pair them by case; the arm's policy hash is printed so
the paper can say which configuration each row is.

Dry by default: every arm is planned and no quota is spent. ``--live`` executes
them one after another.

usage: .venv/bin/python scripts/arm_sweep.py [--config configs/smoke-v4.json]
           [--per-family 1 | --all] [--repeats 3] [--arms b0,ours,...] [--live]
           [--results-prefix results/v4-arms] [--out docs/....md]

``--per-family`` is the smoke: a handful of cases, one repetition, just to see
every arm run. ``--all --repeats 3`` is the formal batch: every case of the
config's manifest, three repetitions, which is what the paper's numbers need --
with one repetition the table can only mark every cell as unverified, because
an arm's own run-to-run spread is unknown (2026-12-09 reported changes smaller
than the spread later measured on the same arms).
"""
import argparse
import json
import os
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from exp_core.lab.budget import task_budget  # noqa: E402

EXP = "configs/experiments"
# label, 论文里的行, 这一臂回答什么, ./run 的额外参数
ARMS = (
    ("b0", "B0", "不用缓存，连复用提示都没有", ["--methods", "bare", "--reuse-hint", "off"]),
    ("b0p", "B0-P", "无缓存 + 复用提示（提示本身的作用）", ["--methods", "bare"]),
    ("b1_openai", "B1", "OpenAI Agents SDK 工具目录缓存（cache_tools_list）", ["--methods", "openai"]),
    ("b2_fastmcp", "B2", "FastMCP ResponseCachingMiddleware（服务端 call 3600 s／list 300 s）", ["--methods", "fastmcp"]),
    ("b3_gateway", "B3", "MCP Gateway Tool Search：混合检索 Top-15 ＋ 前置链", ["--methods", "gateway"]),
    ("b4_merchant", "B4", "Merchant 时间感知整题答案缓存 ＋ 发现缓存", ["--methods", "merchant"]),
    ("b5_mehan", "—", "Mehan：原文是审计研究，不当基线（只作诊断对照）", ["--methods", "mehan"]),
    ("ours", "Ours", "主方法（配置里的 scheduler，v4–v6 的 full 配置是裸 unified_team）",
     ["--methods", "ours"]),
    # 2026-12-10: the A and B arms are written against this one, not against the
    # bare preset -- docs/combo-results.md calls it the combo table's ours arm and
    # docs/field-disclosure.md requires the same parameters. Which of the two is
    # the paper's Ours is still open, so the batch measures both.
    ("ours_ttl8", "Ours", "主方法 + 12-09 的调参（failure_ttl 8、块 4096/12）：A／B 两组的基准",
     ["--methods", "ours", "--ours-policy-file", f"{EXP}/exp3-ours-ttl8.json"]),
    # 2026-12-10: the Ours arm is the bare unified_team, so the A pair the paper
    # reports is the _plain one. The ttl8 pair below stays: docs/combo-results.md
    # reproduces its combo table from it.
    ("cache_only_plain", "A", "只缓存不披露（基准：裸 unified_team，论文报这一条）",
     ["--methods", "ours", "--ours-policy-file", f"{EXP}/exp4-cache-only-plain.json"]),
    ("disclose_only_plain", "A", "只披露不替答（基准：裸 unified_team，论文报这一条）",
     ["--methods", "ours", "--ours-policy-file", f"{EXP}/exp4-disclose-only-plain.json"]),
    ("cache_only", "A", "只缓存不披露：联合机制里缓存那一半（基准：ttl8 那条主臂）", ["--methods", "ours", "--ours-policy-file", f"{EXP}/exp4-cache-only.json"]),
    ("disclose_only", "A", "只披露不替答：披露那一半（基准：ttl8 那条主臂）", ["--methods", "ours", "--ours-policy-file", f"{EXP}/exp4-disclose-only.json"]),
    ("disclose_all", "B", "全量披露：部分披露不是单纯少给信息", ["--methods", "ours", "--ours-policy-file", f"{EXP}/exp2-disclose-all.json"]),
    ("disclose_all_budget", "B", "全量披露、同一发布预算", ["--methods", "ours", "--ours-policy-file", f"{EXP}/exp2-disclose-all-budgeted.json"]),
    ("disclose_all_ttl8", "B", "全量披露，基准是 ttl8 那条主臂（field-disclosure.md 要的同参版）",
     ["--methods", "ours", "--ours-policy-file", f"{EXP}/exp4-disclose-all-ttl8.json"]),
    ("disclose_all_budget_ttl8", "B", "全量披露 + 同一发布预算，基准是 ttl8 那条主臂",
     ["--methods", "ours", "--ours-policy-file", f"{EXP}/exp4-disclose-all-budget-ttl8.json"]),
    # 2026-12-10: both were in configs/experiments/ with a conclusion from 6 and
    # 12 cases on the old code, and neither was in this list, so the hand-off
    # batch went out without them. They are re-measured on the 300 cases.
    ("covered", "B", "块里加一句「本步可直接作答」：省一步才是省 token",
     ["--methods", "ours", "--ours-policy-file", f"{EXP}/exp4-covered-plain.json"]),
    ("srvcache", "2x2", "ours + 服务端响应缓存：传输层和上下文层叠不叠加",
     ["--methods", "ours", "--ours-policy-file", f"{EXP}/exp4-srvcache-plain.json"]),
    ("no_rsi", "RSI", "自动调参之前的 unified：收益有多少不靠调参", ["--methods", "ours", "--ours-policy-file", f"{EXP}/exp1-ours-no-rsi.json"]),
    ("no_m1", "E3", "关掉 M1 工具目录", ["--methods", "ours", "--ours-policy-file", f"{EXP}/exp2-no-m1.json"]),
    ("no_m2", "E3", "关掉 M2 读取结果", ["--methods", "ours", "--ours-policy-file", f"{EXP}/exp2-no-m2.json"]),
    ("no_m3", "E3", "关掉 M3 登录状态", ["--methods", "ours", "--ours-policy-file", f"{EXP}/exp2-no-m3.json"]),
    ("no_m4", "E3", "关掉 M4 写操作记录", ["--methods", "ours", "--ours-policy-file", f"{EXP}/exp2-no-m4.json"]),
)
BY_LABEL = {label: arm for arm in ARMS for label in (arm[0],)}


def subset(manifest, per_family, pick="cheap"):
    """``--cases`` flags for ``per_family`` cases of every store family.

    One case per family is what a smoke needs: each family drives different Host
    code, while the datasets differ only in the task text. Datasets rotate, so a
    five-family subset still touches all three.

    ``pick`` decides which case of a family to take once the dataset is settled:
    ``cheap`` takes the shortest reference solution (its step budget), which is
    what a smoke wants -- the point is that the arm runs, not what it costs, and
    the long cases cost several times more. ``order`` takes the pool order, the
    same case the set itself would lead with.
    """
    document = json.loads(Path(ROOT / manifest).read_text(encoding="utf-8"))
    cases = document["cases"] if isinstance(document, dict) else document
    families = defaultdict(list)
    for case in cases:
        key = "combo" if len(case["stores"]) > 1 else case["stores"][0]
        families[key].append(case)
    chosen, taken = [], defaultdict(int)
    for key in sorted(families, key=lambda k: (k != "combo", k)):
        def order(case):
            budget = task_budget(case["dataset"], case["task_id"])
            return ((taken[case["source_dataset"]], budget, case["order"])
                    if pick == "cheap" else
                    (taken[case["source_dataset"]], case["order"]))
        for _ in range(per_family):
            pool = [c for c in families[key] if c not in chosen]
            if not pool:
                break
            case = min(pool, key=order)
            taken[case["source_dataset"]] += 1
            chosen.append(case)
    return chosen


def plan(profile, config, extra, cases, root, live, model=None, backend=None):
    # sys.executable, not "./run": that script's shebang is `env python3`, so
    # it would pick up whatever python is on PATH rather than the interpreter
    # this sweep was launched with. On a machine where the virtualenv is not
    # activated -- and the hand-off tells people to call .venv/bin/python
    # directly, not to activate it -- every arm died with "No module named
    # 'requests'" while the virtualenv had it installed all along.
    command = [sys.executable, "run", profile, "--config", config, *extra,
               "--results-root", root, "--observe-reads"]
    if model:
        command += ["--model", model]
    for case in cases:
        command += ["--cases", case["case_id"]]
    # The backend decides which CLI -- and so which account's quota -- runs the
    # model: ``claude`` is the Claude plan, ``codex`` the ChatGPT login.
    env = {**os.environ, "MCP_MODEL_BACKEND": backend} if backend else None
    if live:
        return command, subprocess.run(command, cwd=ROOT, env=env).returncode, None
    done = subprocess.run([*command, "--dry-run"], cwd=ROOT, env=env,
                          capture_output=True, text=True)
    try:
        return command, done.returncode, json.loads(done.stdout)
    except ValueError:
        # Without the reason a refused arm reads as a broken script. The most
        # common refusal is the formal-run gate on the related-work arms
        # (exp_core/cli.py: partial adaptations are not formal baselines).
        said = [line for line in (done.stderr or "").splitlines() if line.strip()]
        return command, done.returncode or 1, {"error": said[-1] if said else "无输出"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="configs/smoke-v4.json")
    parser.add_argument("--per-family", type=int, default=1)
    parser.add_argument("--all", action="store_true",
                        help="不取子集：每条臂跑配置里整个 case 集（主表那一批用这个）")
    parser.add_argument("--repeats", type=int,
                        help="每条臂重复几次，默认用配置里的（主表是 3）。"
                             "重复之间只差种子和目录，摆动要靠它才量得出来")
    parser.add_argument("--pick", choices=["cheap", "order"], default="cheap",
                        help="一族里取哪一例：cheap 取参考解最短的（默认），order 取池顺序第一个")
    parser.add_argument("--arms", help="逗号分隔的臂标签，默认全部")
    parser.add_argument("--results-prefix", default="results/v4-arms")
    parser.add_argument("--model", help="覆盖配置里的模型，例如 gpt-6-sol")
    parser.add_argument("--backend", choices=["claude", "codex", "traex"],
                        help="哪个 CLI 跑模型，也就是花哪个账号的额度")
    parser.add_argument("--live", action="store_true", help="真跑；默认只规划，不花额度")
    parser.add_argument("--out", type=Path, help="把表写成 markdown")
    args = parser.parse_args(argv)

    config = json.loads((ROOT / args.config).read_text(encoding="utf-8"))
    wanted = args.arms.split(",") if args.arms else [arm[0] for arm in ARMS]
    unknown = [label for label in wanted if label not in BY_LABEL]
    if unknown:
        parser.error(f"unknown arms: {', '.join(unknown)}")
    cases = [] if args.all else subset(config["manifest"], args.per_family, args.pick)
    repeats = args.repeats if args.repeats is not None else config.get("repeats", 1)
    head = (f"{args.config}（{config['profile']}，{config['manifest']}，"
            f"{args.backend or '按配置'}／{args.model or config.get('model')}）"
            f"，每臂重复 {repeats} 次")
    if args.all:
        document = json.loads((ROOT / config["manifest"]).read_text(encoding="utf-8"))
        held = document["cases"] if isinstance(document, dict) else document
        print(f"{head}，整个 case 集 {len(held)} 例\n")
    else:
        print(f"{head}，每族 {args.per_family} 例（{args.pick}），共 {len(cases)} 例："
              f" {', '.join(c['case_id'] for c in cases)}\n")

    rows, failed, total = [], [], 0
    for label in wanted:
        _, paper, says, extra = BY_LABEL[label]
        root = f"{args.results_prefix}/{label}"
        command, code, document = plan(config["profile"], args.config,
                                       [*extra, "--repeats", str(repeats)],
                                       cases, root, args.live, args.model,
                                       args.backend)
        jobs = (document or {}).get("jobs")
        why = (document or {}).get("error")
        policy = sorted({i["policy_sha256"][:8] for i in (document or {}).get("identities", [])})
        # b0 and b0p share a policy and differ in the run config (reuse_hint).
        config_sha = ((document or {}).get("run_config_sha256") or "")[:8]
        state = "✓" if code == 0 else f"✗ 退出码 {code}"
        total += (jobs or 0) * repeats
        if code:
            failed.append(label)
        print(f"  {state} {label:20s} {paper:5s} jobs {str(jobs or '—'):>3s}  "
              f"policy {','.join(policy) or '—':9s} run_config {config_sha or '—':9s} {says}")
        if why:
            print(f"      ↳ {why}")
        rows.append({"arm": label, "paper": paper, "says": says, "jobs": jobs,
                     "policy": policy, "run_config": config_sha, "root": root,
                     "args": " ".join(extra), "command": " ".join(command)})
    print(f"\n{'真跑' if args.live else '只规划'}：{len(wanted)} 臂"
          + (f"，合计 {total} 次运行" if not args.live else "")
          + (f"；失败 {', '.join(failed)}" if failed else "，全部通过"))
    if args.out:
        # The per-case flags are the script's business; the table carries what
        # defines the arm.
        lines = ["| 臂 | 论文行 | 回答什么 | `./run` 的参数 | 策略 | 运行配置 |",
                 "|---|---|---|---|---|---|"]
        lines += [f"| `{r['arm']}` | {r['paper']} | {r['says']} | `{r['args']}` |"
                  f" `{','.join(r['policy']) or '—'}` | `{r['run_config'] or '—'}` |"
                  for r in rows]
        args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"表写到 {args.out}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
