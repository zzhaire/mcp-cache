"""Re-judge the boolean added questions of runs already on disk.

``exp_core.lab.judge.bound_booleans`` reads a boolean answer by the state the
answer binds to the probe's own entity; the literal comparison it replaces
marked right answers wrong. Runs recorded before the fix keep their original
grades, so this recomputes only the boolean items, from the full answers in
``turn_answers``, and prints what the fix changes per arm.

usage: python -m scripts.rejudge_booleans results/field-cross-dec09 [...]
"""
import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

from exp_core.lab.judge import bound_booleans

CHECK = re.compile(r"answer turn (\d+) (.+)")


def rejudge(row):
    """``[(label, raw_ok, new_status)]`` for the boolean items of one run."""
    out = []
    answers = row.get("turn_answers") or []
    for check in ((row.get("oracle") or {}).get("overlay") or {}).get("checks", []):
        if not isinstance(check.get("want"), bool):
            continue
        match = CHECK.fullmatch(check["check"])
        if not match:
            continue
        turn, label = int(match[1]), match[2]
        text = answers[turn] if turn < len(answers) else ""
        observed = bound_booleans(text, label)
        status = ("ok" if check["want"] in observed else "fail") if len(observed) == 1 else "review"
        out.append((label, bool(check.get("ok")), status))
    return out


def arm_of(path, root, row=None):
    """The arm the run itself recorded; the folder name only as a fallback."""
    # A disclosure trial runs four arms under one method name, so its own
    # label comes first.
    trial = (row or {}).get("lab_options", {}).get("disclosure_trial")
    if trial:
        return str(trial)
    for key in ("arm", "method"):
        if row and row.get(key):
            return str(row[key])
    parts = path.relative_to(root).parts
    return parts[0] if parts else "?"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("roots", nargs="+", type=Path)
    args = parser.parse_args()
    for root in args.roots:
        totals = defaultdict(lambda: defaultdict(int))
        for path in sorted(root.rglob("*.result.json")):
            try:
                row = json.loads(path.read_text())
            except ValueError:
                continue
            items = rejudge(row)
            if not items:
                continue
            arm = arm_of(path, root, row)
            for _, raw_ok, status in items:
                totals[arm]["items"] += 1
                totals[arm]["raw_ok"] += raw_ok
                totals[arm][status] += 1
                if not raw_ok and status == "ok":
                    totals[arm]["fixed_to_ok"] += 1
                if raw_ok and status == "fail":
                    totals[arm]["fixed_to_fail"] += 1
                if raw_ok and status == "review":
                    totals[arm]["was_ok_now_review"] += 1
        if not totals:
            print(f"{root}: 没有布尔加问项")
            continue
        print(f"\n{root}")
        print(f"{'臂':<14}{'布尔项':>7}{'原判对':>8}{'新判对':>8}{'新判错':>8}{'待核':>7}"
              f"{'原错→新对':>11}{'原对→新错':>11}")
        for arm, count in sorted(totals.items()):
            print(f"{arm:<14}{count['items']:>7}{count['raw_ok']:>8}{count['ok']:>8}"
                  f"{count['fail']:>8}{count['review']:>7}"
                  f"{count['fixed_to_ok']:>11}{count['fixed_to_fail']:>11}")


if __name__ == "__main__":
    main()
