"""Rerun the two declared parallel tasks. All other tasks use sequential policies."""

import sys
from pathlib import Path

from replay import HERE, check
from summarize import write

sys.path.insert(0, str(HERE.parent / "v6"))
from parallel import measure


def main(folder):
    rows = []
    for suite, case, task in check.cases("extra"):
        if suite != "lab-par" or not task.get("parallel"):
            continue
        base, a = measure(case, task, False)
        joint, b = measure(case, task, True)
        assert a.receipts == b.receipts
        assert a.calls - b.calls == b.saved == base["requests"] - joint["requests"]
        for label, r, client in (("base", base, a), ("joint", joint, b)):
            assert r["passed"] and r["audit_measured"]
            assert not (
                r["stale_values"] or r["after_revocation"] or r["audit_check_failed"]
            )
            rows.append(
                dict(
                    case=case,
                    mode=label,
                    requests=r["requests"],
                    passed=r["passed"],
                    bank_rpc=client.calls,
                    saved=client.saved,
                    receipts=len(client.receipts),
                    stale=r["stale_values"],
                    revoked=r["after_revocation"],
                    code=r["code_sha256"],
                )
            )
    assert len(rows) == 4
    write(folder / "parallel.csv", rows)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
