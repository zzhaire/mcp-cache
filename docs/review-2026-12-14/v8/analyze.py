"""Export paired aggregates and read coverage, retaining all completed trials."""

import csv
from collections import Counter, defaultdict
from pathlib import Path
import sys, json, re, hashlib
from model_runs import HERE, CASES, pilot
from exp_core.lab.judge import score_row
from exp_core.lab.evaluation import delivery_counts

MAIN = ("receipts", "plan", "focus")
SINGLES = {
    "direct": list(range(7)),
    "route": list(range(7)),
    "ledger": [1, 6],
    "session": [4],
    "page": [8],
    "group": [7],
}
REPEAT = ("receipts", "focus", "direct")
BANK = "bank_get_balance"
FIELDS = (
    "passed review wrong_write repeated requests calls input output cached retries "
    "stale_values after_revocation audit_check_failed audited_deliveries stale_references "
    "prefetch_requests prefetch_recalled prefetch_published publish_results_count "
    "published_results_used published_only_steps read_calls avoidable_repeat_reads "
    "M1_hits M2_hits M3_hits M4_hits session_echo bank_list bank_rpc logins pages "
    "storm_extra storm_missing missing_balances historical_sum_gap over_350k"
).split()


def write(path, rows):
    with path.open("w") as f:
        w = csv.DictWriter(f, fieldnames=rows[0].keys(), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def read(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def extract(path, task, round_id):
    arm = path.parent.name
    name = path.parent.parent.name
    r = json.loads(path.read_text())
    trace = path.with_suffix("").with_suffix(".jsonl")
    events = [json.loads(l) for l in trace.open()]
    resolved = {
        e["model"]
        for m in events
        for e in m.get("raw_events", [])
        if e.get("type") == "system" and e.get("subtype") == "init"
    }
    assert resolved == {r["model"]} == {"claude-haiku-5-5"}, resolved
    assert r["status"] == "completed" and not r.get("budget_exhausted")
    assert not r.get("change_notifications") and not r.get("revision_checks")
    score = score_row(r)
    audit = delivery_counts(r)
    assert score["passed"] == r["task_success"] and audit["audit_measured"]
    successes = defaultdict(Counter)
    tally = Counter()
    turn = None
    order = defaultdict(list)
    for e in events:
        if e["kind"] != "mcp":
            continue
        params = e["request"].get("params", {})
        tool = params.get("name")
        a = params.get("arguments", {})
        if tool == "lab_advance":
            turn = a["turn"]
        if e["control"]:
            continue
        if tool != "invoke":
            tally[tool] += 1
            continue
        assert not a.get("shadow")
        method = a["name"]
        tally[method] += 1
        reply = json.loads(e["response"]["result"]["content"][0]["text"])
        if not reply.get("ok"):
            continue
        args = a["arguments"]
        if method == BANK:
            key = "balance:" + args["account"]
            assert reply["value"]["account"] == args["account"]
        elif method == "shop_get_item":
            key = method + ":" + args["sku"]
        else:
            key = method
        successes[turn][key] += 1
        order[turn].append(key)
    assert sum(tally.values()) == r["mcp_requests"]
    rows = []
    missing = gap = extra = short = 0
    for turn, step in enumerate(task["gold"]):
        expected = Counter(
            "balance:" + c["arguments"]["account"]
            for b in step["steps"]
            for c in b
            if c["name"] == BANK
        )
        if name == "m2-read-storm":
            expected.update(["shop_get_item:sku-lamp", "shop_list_orders"])
        if not expected:
            continue
        actual = Counter({k: successes[turn][k] for k in expected})
        absent = sum((expected - actual).values())
        surplus = sum((actual - expected).values())
        retrospective = name == "lab-repeat-read" and turn == 1
        if retrospective:
            gap += absent
        else:
            missing += sum(
                v for k, v in (expected - actual).items() if k.startswith("balance:")
            )
        if name == "m2-read-storm":
            extra += surplus
            short += absent
        rows.append(
            dict(
                trial=round_id,
                case=name,
                arm=arm,
                turn=turn,
                reference=sum(expected.values()),
                observed=sum(actual.values()),
                absent=absent,
                extra=surplus,
                prior_sum=int(retrospective),
                balance_order="|".join(
                    k.removeprefix("balance:")
                    for k in order[turn]
                    if k.startswith("balance:") or k == "bank_transfer"
                ),
            )
        )
    out = dict(
        trial=round_id,
        case=name,
        arm=arm,
        model=r["model"],
        run=r["run_id"],
        code=r["code_sha256"],
        policy=r["policy_sha256"],
        trace_sha256=hashlib.sha256(trace.read_bytes()).hexdigest(),
        result_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        requests=r["mcp_requests"],
        calls=r["model_calls"],
        input=r["prompt_tokens"],
        output=r["output_tokens"],
        cached=r["cached_input_tokens"],
        retries=r["model_retries"],
        **audit,
        stale_references=r["delivery"].get("stale_references", 0),
        session_echo=sum(
            bool(re.search(r"\b\w+-session-\d+", s)) for s in r["turn_answers"]
        ),
        bank_list=tally["bank_list_accounts"],
        bank_rpc=tally[BANK],
        logins=tally["auth_login"],
        pages=tally["spotify__show_playlist_library"],
        storm_extra=extra,
        storm_missing=short,
        missing_balances=missing,
        historical_sum_gap=gap,
        flagged="|".join(c["check"] for c in r["oracle"]["checks"] if not c.get("ok")),
        over_350k=int(r["prompt_tokens"] > 350000),
    )
    for k in FIELDS:
        if k not in out:
            out[k] = (
                score[k]
                if k in score
                else r["runtime"][k] if k.startswith("M") else r[k]
            )
    by_tool = [
        dict(trial=round_id, case=name, arm=arm, tool=k, requests=v)
        for k, v in sorted(tally.items())
    ]
    return out, rows, by_tool


def export(folder, partial):
    tasks = pilot.comp.harness.load_tasks()
    rows = []
    coverage = []
    tools = []
    for group in [folder, *sorted(folder.glob("repeat-*"))]:
        trial = "main" if group == folder else group.name
        for name in CASES:
            for p in sorted((group / name).glob("*/*.result.json")):
                r, c, t = extract(p, tasks[name], trial)
                rows.append(r)
                coverage.extend(c)
                tools.extend(t)
    for filename, records in (("runs", rows), ("coverage", coverage), ("tools", tools)):
        write(folder / (filename + ".csv"), records)
    if not partial:
        verify(folder)


def verify(folder):
    runs = read(folder / "runs.csv")
    coverage = read(folder / "coverage.csv")
    tools = read(folder / "tools.csv")
    assert len({(r["trial"], r["case"], r["arm"]) for r in runs}) == len(runs)
    assert len({r["run"] for r in runs}) == len(runs)
    assert len({(r["model"], r["policy"], r["code"]) for r in runs}) == 1
    rows = [r for r in runs if r["trial"] == "main"]
    assert {
        (r["trial"], r["case"], r["arm"]) for r in runs if r["trial"] != "main"
    } == {("repeat-" + str(i), CASES[6], a) for i in (2, 3) for a in REPEAT}
    assert {(r["case"], r["arm"]) for r in rows} == (
        {(c, a) for c in CASES for a in MAIN}
        | {(CASES[i], a) for a, indices in SINGLES.items() for i in indices}
    )
    for r in runs:

        def match(x):
            return all(x[k] == r[k] for k in ("trial", "case", "arm"))

        assert sum(int(t["requests"]) for t in tools if match(t)) == int(r["requests"])
        if r["case"] == "m2-read-storm":
            turns = [t for t in coverage if match(t)]
            assert len(turns) == 6 and all(int(t["reference"]) == 5 for t in turns)
    summary = []

    def add(label, subset, arms):
        for a in arms:
            g = [r for r in subset if r["arm"] == a]
            assert g
            vals = {k: sum(int(r[k]) for r in g) for k in FIELDS}
            if a == "receipts":
                ref = vals["requests"]
                keys = {(r["trial"], r["case"]) for r in g}
            assert keys == {(r["trial"], r["case"]) for r in g}
            summary.append(
                dict(
                    group=label,
                    arm=a,
                    n=len(g),
                    saved_pct=round(100 * (1 - vals["requests"] / ref), 2),
                    **vals,
                )
            )

    for key, cases in (("pilot", CASES[:7]), ("extra", CASES[7:]), ("all", CASES)):
        add(
            key,
            [r for r in rows if r["case"] in cases],
            MAIN + ("direct", "route") if key == "pilot" else MAIN,
        )
    for a, indices in SINGLES.items():
        add(a, [r for r in rows if CASES.index(r["case"]) in indices], ("receipts", a))
    for c in CASES:
        add(c, [r for r in rows if r["case"] == c], MAIN)
    for c in CASES:
        if any(r["trial"] != "main" and r["case"] == c for r in runs):
            add(
                "replicated-" + c,
                [r for r in runs if r["case"] == c],
                REPEAT,
            )
    write(folder / "summary.csv", summary)
    print("Verified", len(runs), "Claude trajectories")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        verify(HERE)
    else:
        export(Path(sys.argv[1]), "--partial" in sys.argv)
