"""Optimistic accounting, not a runnable policy or a universal lower bound."""

from pathlib import Path
import sys
from report20 import read, save, total, ROOT


def analyze(folder):
    wire = [x for x in read(folder / "wire.csv") if x["mode"] == "live"]
    raw = total(wire, "paid")
    failures = total(wire, "failed")
    data = read(folder / "by-tool.csv")
    repeat = total(data, "repeat")
    residual = repeat - total(data, "repeated_either")
    other = total(data, "success") - total(data, "either")

    def count(tool, field):
        return total([x for x in wire if x["tool"] == tool], field)

    logins = count("auth_login", "repeat")
    catalogs = count("lab_list_tools", "repeat")
    effects = (
        raw
        - failures
        - total(data, "success")
        - sum(count(t, "paid") for t in ("auth_login", "auth_logout", "lab_list_tools"))
    )
    assert (failures, repeat, residual, other, logins, catalogs, effects) == (
        52,
        1182,
        31,
        45,
        25,
        34,
        187,
    )
    unclassified = {
        x["tool"]: int(x["repeat"]) - int(x["repeated_either"])
        for x in data
        if x["repeat"] != x["repeated_either"]
    }
    assert unclassified == {
        "ref_get_rate": 1,
        "supervisor__show_profile": 12,
        "supervisor__show_account_passwords": 18,
    }
    rows = []
    for budget, discount in [
        ("repeat_without_witness", residual),
        ("plus_all_failures", residual + failures),
        ("all_unwitnessed_and_all_failures", other + failures),
        ("plus_repeated_logins_and_catalogs", other + failures + logins + catalogs),
    ]:
        rows.append(
            dict(
                relaxation=budget,
                free=discount,
                remaining=raw - discount,
                delta_vs_2369=raw - discount - 2369,
            )
        )
    if folder == ROOT:
        assert read(folder / "frontier.csv") == [
            {k: str(v) for k, v in r.items()} for r in rows
        ]
    else:
        save(folder / "frontier.csv", rows)
    print("Verified counts for four hypothetical discounts.")


if __name__ == "__main__":
    analyze(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT)
