"""Hand the main table to someone else's machine, and take the results back.

``.venv/bin/python scripts/handoff.py suite``    - pack what the other machine
                                                   needs that git does not carry
``.venv/bin/python scripts/handoff.py check``    - does this machine hold the
                                                   same suite as the manifest?
``.venv/bin/python scripts/handoff.py results``  - pack a finished run for the
                                                   trip back
``.venv/bin/python scripts/handoff.py verify``   - what came back: is it the run
                                                   we asked for?

Why each of the three exists:

* **suite** - ``data/recon-*-tasks.json`` is 52 MB of rebuilt benchmark tasks
  and ``.gitignore`` holds it out of the repository, so a clone does not have
  the tasks the case files point at. The other machine could rebuild them
  (``./run recon-build``), but a rebuild reads its own copy of AppWorld and
  tau2-bench, and the AppWorld wording fixes of 2026-12-10 live in
  ``data/recon/appworld.py``: if any of that differs, the cases differ and the
  runs cannot be compared with ours. Shipping the files removes the question.
* **check** - ``suite_sha256`` in a run record does not change when a suite is
  rebuilt under the same name (2026-12-09), so a run can look comparable and
  not be. This compares the files themselves, before the run starts.
* **verify** - the results come back from a machine whose environment nobody
  here set up. Three things decide whether they can go in our table, and all
  three are written into every row: the code and run configuration they ran
  under, and the model backend (``claude-haiku-5-5`` through the Claude CLI is
  not the same agent as the same model through another CLI). This reads them
  back off the rows instead of taking anyone's word for it.
* **results** - of a finished run, only ``*.result.json`` is read to build the
  table (``exp_core/lab/table.py``); the raw model traces are 95% of the bytes
  (measured on ``results/v4-arms``: 119 MB of traces against 6.7 MB of
  results). Packing the small half turns a ~1.2 GB return trip into ~70 MB.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# What a clone does not have, and what the main table needs.
# The suite the other machine cannot rebuild byte-for-byte. The three
# recon-*-tasks.json pools are the adapted cases; the three *-tasks.json below
# them are the original benchmark pools, which data/manifest.json freezes by
# sha256 and exp_core/cli.py validates at the start of every run, --dry-run
# included -- so without them nothing runs at all. They stay out of git
# because they derive from BFCL, tau2-bench and AppWorld, and travel in this
# package instead (512 KB).
SUITE = ["data/main-v6-cases.json", "data/smoke-v6-cases.json",
         "data/ablation-cases.json",
         "data/recon-appworld-tasks.json", "data/recon-bfcl-tasks.json",
         "data/recon-tau2-tasks.json",
         "data/appworld-tasks.json", "data/bfcl-tasks.json",
         "data/tau2-tasks.json"]
# The three batches the hand-off runs, and the profile each goes through. The
# related-work arms run as "smoke" on purpose: exp_core/cli.py refuses a formal
# run of a method whose reproduction_status is partial_adaptation, which is what
# openai, fastmcp, gateway and merchant are.
BATCHES = (("full-v6", "full"), ("rw-v6", "smoke"), ("full-v6-ablation", "full"))
# What the table reads back, and the records that say which run it was.
RESULTS = ("*.result.json", "run.json", "matrix-summary.jsonl", "plan.json",
           "cases.json")
MANIFEST = "MANIFEST.json"
# The one-package hand-off: the suite, plus the two pages that say what to do
# with it. Deliberately not named README.md -- the archive is meant to be
# extracted at the repository root, where that name is already taken.
# 包里只放这一页。详细版留在 git 里（docs/handoff-main-v6.md）——第一步就是 clone，
# 到了需要翻细节的时候他手上已经有了，没必要让包里多出一份厚的。
PAGES = (("HANDOFF.md", "docs/handoff-readme.md"),)
# The smoke packages carry their own page: one command, not three, and the
# point of the exercise is different -- see every arm run under a model we
# have not used, and measure what that model's CLI re-sends every turn.
PAGES_SMOKE = (("HANDOFF.md", "docs/handoff-smoke.md"),)


def digest(path):
    if not Path(path).exists():
        raise SystemExit(
            f"{Path(path).name} 不在 {Path(path).parent}。\n"
            "这一步要比的就是 git 里没有的那些文件，所以先按第 1 步把包里的 "
            "data/ 拷进仓库根目录，再跑一次 check。")
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def run_config(config="full-v6", profile="full", model=None, backend=None):
    """The run configuration hash the other machine has to reproduce.

    The model is part of that hash, and the smoke packages exist to run the
    same arms under a different one, so each of them carries its own value --
    on the smoke set, claude-haiku-5-5 is 83938c90 where claude-opus-5-5 is
    d20cbb7f. The backend travels in the environment, the way arm_sweep passes
    it, because it decides which CLI (and so which account) answers.
    """
    command = [sys.executable, "run", profile, "--config",
               f"configs/{config}.json", "--dry-run"]
    if model:
        command += ["--model", model]
    env = {**os.environ, "MCP_MODEL_BACKEND": backend} if backend else None
    out = subprocess.run(command, cwd=ROOT, capture_output=True, text=True,
                         env=env)
    for line in out.stdout.splitlines():
        if line.startswith("{"):
            plan = json.loads(line)
            first = (plan.get("identities") or [{}])[0]
            return {"run_config_sha256": plan.get("run_config_sha256"),
                    "code_sha256": first.get("code_sha256"),
                    "jobs_per_repetition": plan.get("jobs"),
                    "step_budget": plan.get("step_budget")}
    return {"error": (out.stderr or out.stdout)[-400:]}


def batches():
    """One entry per batch. code_sha256 is the same for all of them -- it is the
    code, not the configuration -- so it also stays at the top level, where
    ``check`` and the older manifests look for it."""
    return {name: run_config(name, profile) for name, profile in BATCHES}


SMOKE = ("smoke-v6", "smoke")
# The candidates a smoke package offers. The model is part of
# run_config_sha256, so a package cannot pin one hash and still let the other
# machine choose -- it carries the hash of every candidate instead, and
# `check --model X` picks the row. Adding a name here costs one dry run at
# packing time and nothing at run time.
SMOKE_MODELS = (("claude-opus-5-5", "claude"),
                ("claude-sonnet-5-5", "claude"),
                ("claude-haiku-5-5", "claude"),
                ("claude-haiku-4-5", "claude"),
                ("claude-fable-5-2", "claude"),
                ("gpt-6-sol", "codex"),
                ("gpt-6-luna", "codex"),
                ("gpt-6-astra", "codex"),
                # The model the v1 and v2 configs ran on, through the backend
                # those runs used. Still priced here so a comparison against
                # the original numbers does not need a new package.
                ("DeepSeek-V4.1-Flash", "traex"))


def menu_key(model, backend):
    """How one candidate is named in the manifest and on the command line."""
    return f"{model}|{backend}" if backend else model


def smoke_menu(candidates=SMOKE_MODELS):
    """Every candidate's run configuration hash, computed once at packing."""
    menu = {}
    for model, backend in candidates:
        print(f"  算 {menu_key(model, backend)} …", flush=True)
        menu[menu_key(model, backend)] = run_config(
            *SMOKE, model=model, backend=backend)
    return menu


def smoke_batches(model=None, backend=None):
    """The one batch a smoke package runs: every arm over the 18 smoke cases."""
    return {SMOKE[0]: run_config(*SMOKE, model=model, backend=backend)}


def manifest(per_batch=None, extra=None):
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT,
                          capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT,
                           capture_output=True, text=True).stdout.strip()
    per_batch = per_batch if per_batch is not None else batches()
    first = next(iter(per_batch.values()))
    return {"git_head": head,
            "git_dirty_files": len(dirty.splitlines()),
            "files": {name: digest(ROOT / name) for name in SUITE},
            "batches": per_batch,
            **(extra or {}),
            **first}


def add_text(tar, arcname, text):
    import io
    raw = text.encode()
    info = tarfile.TarInfo(arcname)
    info.size = len(raw)
    tar.addfile(info, io.BytesIO(raw))


def pack_suite(out, pages=(), record=None):
    record = record if record is not None else manifest()
    with tarfile.open(out, "w:gz") as tar:
        for name in SUITE:
            tar.add(ROOT / name, arcname=name)
        for arcname, source in pages:
            tar.add(ROOT / source, arcname=arcname)
        add_text(tar, MANIFEST, json.dumps(record, indent=1, ensure_ascii=False))
    print(f"{out}  ({out.stat().st_size / 1e6:.1f} MB)")
    if pages:
        with tarfile.open(out) as tar:
            print("里面是：")
            for name in tar.getnames():
                print(f"  {name}")
        print()
    print(json.dumps(record, indent=1, ensure_ascii=False))
    if record["git_dirty_files"]:
        print(f"\n!! {record['git_dirty_files']} 个文件还没提交。对方的 code_sha256 "
              f"只有在代码一致时才等于 {record.get('code_sha256', '?')[:12]}，"
              f"先提交并让他 checkout 同一个 commit。")
    return 0


def check(path, model=None, backend=None):
    """Compare this machine against a manifest (the file, or inside the tgz)."""
    path = Path(path)
    if path.suffix in (".tgz", ".gz"):
        with tarfile.open(path) as tar:
            named = [name for name in tar.getnames()
                     if Path(name).name == MANIFEST]
            if not named:
                print(f"{path} 里没有 {MANIFEST}")
                return 1
            want = json.loads(tar.extractfile(named[0]).read())
    else:
        want = json.loads(path.read_text())
    # A smoke package carries a menu rather than one model, because the model
    # is part of run_config_sha256 and the choice is the other machine's. The
    # chosen row becomes the expected batch, so everything below compares the
    # same way it does for the full package.
    menu = want.get("menu") or {}
    unpriced = False
    if menu:
        want.pop("run_config_sha256", None)
        chosen = menu_key(model, backend) if model else None
        if chosen is not None and chosen not in menu:
            # A model we never priced is not an error. code_sha256 and the
            # data files are checked on their own, and run_config_sha256 is
            # derived from this machine's own plan -- so compute it, print it,
            # and let it travel back with the results instead of blocking.
            mine = run_config(*SMOKE, model=model, backend=backend)
            print(f"冒烟包：{chosen.replace('|', '，backend ')}"
                  f"——这个模型我这边没预先算过哈希。\n")
            print(f"     这台机器算出 run_config "
                  f"{str(mine.get('run_config_sha256'))[:16]}，"
                  f"{mine.get('jobs_per_repetition')} 个任务／次")
            print("     把这一行连结果一起发回来，我这边照它对齐就行；"
                  "下面照常核题库和代码。\n")
            want["batches"] = {}
            unpriced = True
        elif chosen is None:
            print("冒烟包。这个包预先算好了下面这些模型的哈希，"
                  "用 --model（codex 的还要 --backend codex）再核一次：")
            for key in menu:
                print(f"     {key.replace('|', '  --backend ')}")
            print("     要跑别的模型也行——照样 --model 传进来，"
                  "它会把算出的哈希打出来让你回传。")
            print("\n下面只核和模型无关的部分（题库和代码）。\n")
            want["batches"] = {}
        else:
            print(f"冒烟包：{chosen.replace('|', '，backend ')}，"
                  f"{SMOKE[0]} 一批\n")
            want["batches"] = {SMOKE[0]: menu[chosen]}
            want["run_config_sha256"] = menu[chosen].get("run_config_sha256")
    if menu:
        # code_sha256 and the data files do not depend on the model, so even
        # before a choice is made this machine can be checked on both -- using
        # any candidate's dry run to get there.
        pick = (model, backend) if want["batches"] else (
            (model, backend) if model else SMOKE_MODELS[0])
        here = manifest(smoke_batches(*pick))
        if not want["batches"]:
            here["batches"] = {}
            here.pop("run_config_sha256", None)
    else:
        here = manifest()
    compared = (("run_config_sha256", "code_sha256") if want.get("batches")
                else ("code_sha256",))
    bad = 0
    for name, value in want["files"].items():
        mine = here["files"].get(name)
        same = mine == value
        bad += not same
        print(f"{'ok  ' if same else '差异'} {name}")
        if not same:
            print(f"       套件里 {value[:16]}  这台机器 {mine and mine[:16]}")
    # A dry run that failed leaves every hash None, and the reason was captured
    # into {"error": ...} and never shown -- which reads as "nothing matches"
    # with no clue why. Say it out loud instead.
    broken = [(name, info.get("error"))
              for name, info in (here.get("batches") or {}).items()
              if info.get("error")]
    if broken:
        print("!! 这台机器的空跑失败了，所以下面的哈希全是 None。原因：")
        for name, why in broken:
            tail = [ln for ln in (why or "").strip().splitlines() if ln.strip()]
            print(f"     [{name}] {tail[-1] if tail else '(没有任何输出)'}")
        print("     最常见的两个：related_work/ 没拉下来（git clone 应该带上它），"
              "或者 data/ 下的\n     题库还没从包里拷进来（第 1 步）。")
        print()
    for key in compared:
        same = here.get(key) == want.get(key)
        bad += not same
        print(f"{'ok  ' if same else '差异'} {key}: {str(here.get(key))[:16]}"
              + ("" if same else f"  套件里 {str(want.get(key))[:16]}"))
    # Each batch has its own run configuration; a manifest from before the
    # related-work and ablation batches carries only the main one.
    for name, mine in (here.get("batches") or {}).items():
        theirs = (want.get("batches") or {}).get(name)
        if theirs is None:
            print(f"注意 套件里没有 {name} 这一批（旧套件），这台机器算出 "
                  f"{str(mine.get('run_config_sha256'))[:16]}，{mine.get('jobs_per_repetition')} 个任务／次")
            continue
        same = mine.get("run_config_sha256") == theirs.get("run_config_sha256")
        bad += not same
        print(f"{'ok  ' if same else '差异'} {name}: run_config "
              f"{str(mine.get('run_config_sha256'))[:16]}，"
              f"{mine.get('jobs_per_repetition')} 个任务／次"
              + ("" if same else f"  套件里 {str(theirs.get('run_config_sha256'))[:16]}"))
    if here["git_head"] != want.get("git_head"):
        print(f"注意 git HEAD 不同：这台 {here['git_head'][:12]}，"
              f"套件来自 {str(want.get('git_head'))[:12]}")
    # Without a model there is nothing to say about the run configuration yet,
    # so do not call it ready to run -- half of what matters is unchecked.
    print("\n" + (f"{bad} 处不一致——先对齐，不然跑出来的数没法和我们的比。" if bad
                  else "题库和代码都对，run_config 也打在上面了——"
                  "连结果一起发回来就行，可以开跑。" if unpriced
                  else "题库和代码都对。选好模型再核一次，确认那一行的 run_config。"
                  if menu and not want.get("batches") else "套件一致，可以开跑。"))
    return 1 if bad else 0


def pack_results(root, out):
    root = Path(root)
    if not root.is_dir():
        raise SystemExit(f"{root}: 没有这个目录")
    names = sorted(p for pattern in RESULTS for p in root.rglob(pattern))
    if not names:
        raise SystemExit(f"{root}: 一个 {RESULTS[0]} 都没有，这次运行还没出结果？")
    with tarfile.open(out, "w:gz") as tar:
        for path in names:
            tar.add(path, arcname=str(path.relative_to(root.parent)))
    runs = sum(1 for p in names if p.name.endswith(".result.json"))
    print(f"{out}  ({out.stat().st_size / 1e6:.1f} MB)，{len(names)} 个文件，"
          f"{runs} 次运行的结果")
    print("模型原始轨迹（*.jsonl）没有打进来：出表不需要，要查某一例再单独取。")
    return 0


def verify(root, against=None):
    """Read a returned run back: one code version, one configuration, one backend."""
    rows = []
    for path in sorted(Path(root).rglob("*.result.json")):
        try:
            rows.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            print(f"读不出来: {path}")
    if not rows:
        raise SystemExit(f"{root}: 一个 *.result.json 都没有")
    import collections
    by_arm = collections.Counter(r.get("arm") for r in rows)
    cases = {r.get("case_id") for r in rows}
    both = sum(1 for c in cases
               if {r.get("arm") for r in rows if r.get("case_id") == c} >= {"bare", "ours"})
    status = collections.Counter(r.get("status") for r in rows)
    print(f"{len(rows)} 次运行，{len(cases)} 个 case，两条臂都有的 {both} 个")
    print(f"  臂: {dict(by_arm)}")
    print(f"  状态: {dict(status)}")
    print(f"  触预算: {sum(1 for r in rows if r.get('budget_exhausted'))}"
          f"  用量不全: {sum(1 for r in rows if r.get('usage_unknown_attempts'))}")
    bad = 0
    # Two fields vary for reasons that are correct, and flagging them made the
    # one real alarm (mixed code or mixed backend) something nobody reads:
    #   run_config_sha256 -- exp_core/cli.py runs repetition n with seed+n and
    #     the seed is part of the hash, so a correct --repeats 3 run has three.
    #     Uniqueness only means anything inside one seed.
    #   scheduler_policy_sha256 -- a sweep root holds every arm, and the arms
    #     differ by exactly this hash. One arm's directory should have one.
    by_seed = collections.defaultdict(list)
    for row in rows:
        by_seed[row.get("seed")].append(row)
    for field in ("code_sha256", "run_config_sha256", "model", "model_backend",
                  "scheduler_preset", "scheduler_policy_sha256"):
        seen = collections.Counter(str(r.get(field)) for r in rows if r.get(field))
        if field == "run_config_sha256":
            one = all(len({str(r.get(field)) for r in group if r.get(field)}) <= 1
                      for group in by_seed.values())
            note = (f"       {len(by_seed)} 个种子 → {len(seen)} 个哈希，"
                    "每个种子内部唯一就对了（一个重复一个种子）")
        elif field == "scheduler_policy_sha256":
            one = True  # informational: a sweep root is many arms by design
            note = ("       一个 sweep 根下每条臂一个哈希，这是对的；"
                    "单臂目录里该只有一个")
        else:
            one, note = len(seen) <= 1, None
        bad += not one
        shown = ", ".join(f"{k[:40]}×{n}" for k, n in seen.most_common(4))
        print(f"{'ok  ' if one else '混了'} {field}: {shown or '（这条臂没有这项）'}")
        if note and len(seen) > 1:
            print(note)
    if against:
        want = json.loads(Path(against).read_text()) if not str(against).endswith(
            (".tgz", ".gz")) else None
        if want is None:
            with tarfile.open(against) as tar:
                named = [name for name in tar.getnames()
                         if Path(name).name == MANIFEST]
                if not named:
                    raise SystemExit(f"{against} 里没有 {MANIFEST}")
                want = json.loads(tar.extractfile(named[0]).read())
        for field in ("code_sha256", "run_config_sha256"):
            theirs = {str(r.get(field)) for r in rows}
            # The manifest records the first repetition's run configuration, so
            # for that field "one of these matches" is the honest test; the
            # others differ only by seed.
            same = (theirs == {str(want.get(field))} if field == "code_sha256"
                    else str(want.get(field)) in theirs)
            bad += not same
            print(f"{'ok  ' if same else '差异'} {field} 和套件一致"
                  + ("" if same else f"：他们 {sorted(theirs)[0][:16]}，"
                                     f"套件 {str(want.get(field))[:16]}")
                  + (f"（{len(theirs)} 个，套件记的是第一个重复）"
                     if same and field == "run_config_sha256" and len(theirs) > 1
                     else ""))
    print("\n" + ("可以出表。" if not bad else
                  f"{bad} 处不对——出表前先弄清楚，别混着算。"))
    return 1 if bad else 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="handoff.py")
    sub = parser.add_subparsers(dest="what", required=True)
    one = sub.add_parser("suite", help="打包要发给对方的套件")
    one.add_argument("--out", type=Path, default=ROOT / "main-v6-suite.tgz")
    full = sub.add_parser("package", help="打一个完整交接包（套件 + 两页说明）")
    full.add_argument("--out", type=Path, default=ROOT / "mcp-cache-handoff.tgz")
    smoke = sub.add_parser("smoke", help="打一个冒烟包（全部臂跑 18 例，模型由对方选）")
    smoke.add_argument("--model", action="append", default=None,
                       metavar="模型[:后端]",
                       help="候选模型，可给多次；不给就用默认那一组")
    smoke.add_argument("--out", type=Path, default=None)
    two = sub.add_parser("check", help="核对这台机器的套件是否一致")
    two.add_argument("manifest", nargs="?", default=str(ROOT / "main-v6-suite.tgz"))
    two.add_argument("--model", default=None, help="冒烟包：要跑哪个模型")
    two.add_argument("--backend", default=None,
                     choices=("claude", "codex", "traex"),
                     help="冒烟包：哪个 CLI 答")
    three = sub.add_parser("results", help="打包跑完的结果（不含轨迹）")
    three.add_argument("root", help="例如 results/main-v6")
    three.add_argument("--out", type=Path, default=None)
    four = sub.add_parser("verify", help="核对收回来的结果")
    four.add_argument("root", help="解开后的结果目录")
    four.add_argument("--against", default=None,
                      help="套件包或 MANIFEST.json：比对代码和配置哈希")
    args = parser.parse_args(argv)
    if args.what == "check":
        return check(args.manifest, args.model, args.backend)
    if args.what == "verify":
        return verify(args.root, args.against)
    if args.what == "suite":
        return pack_suite(args.out)
    if args.what == "package":
        return pack_suite(args.out, PAGES)
    if args.what == "smoke":
        candidates = SMOKE_MODELS
        if args.model:
            candidates = tuple(
                (spec.split(":", 1)[0],
                 spec.split(":", 1)[1] if ":" in spec else None)
                for spec in args.model)
        menu = smoke_menu(candidates)
        record = manifest(smoke_batches(*candidates[0]))
        record.pop("run_config_sha256", None)
        record["menu"] = menu
        out = args.out or ROOT / "mcp-cache-smoke.tgz"
        return pack_suite(out, PAGES_SMOKE, record)
    out = args.out or ROOT / f"{Path(args.root).name}-results.tgz"
    return pack_results(args.root, out)


if __name__ == "__main__":
    sys.exit(main())
