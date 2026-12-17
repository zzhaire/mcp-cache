"""New independent tests: evolving report scope. No benchmark task is edited."""

from stress25 import (
    fixture,
    KINDS,
    Path,
    patch,
    pressure24,
    check,
    write,
    Session,
    Router,
    score_row,
    sys,
    subprocess,
    adapt,
    final19,
)


def make(key, seed):
    t = fixture(key, seed)
    t["id"] = "rotate-" + t["id"]
    for j, g in enumerate(t["gold"]):
        if j % 2 == 0:
            continue
        t["turns"][j] = t["turns"][j].split("; the exchange rate")[0] + "."
        for i, b in enumerate(g["steps"]):
            g["steps"][i] = [c for c in b if not c["name"].startswith("ref_")]
        g["answer"] = "; ".join(x for x in g["answer"].split("; ") if "[rate]" not in x)
        t["expected"]["answers"] = [
            x
            for x in t["expected"]["answers"]
            if x["turn"] != j
            or not (set(x["labels"].values()) & t["initial"]["ref"]["rates"].keys())
        ]
    return t


def small(out, n, modes):
    rows = []
    with (
        patch.object(pressure24, "Stage", Router),
        patch.object(pressure24, "Roster", Session),
    ):
        for seed in range(29500, 29500 + n):
            for kind in KINDS:
                t = make(kind, seed)
                ref, _ = pressure24.attempt(t, "strict")
                assert score_row(ref)["passed"]
                for mode in modes:
                    run, stats = pressure24.attempt(t, mode)
                    rows.append(
                        dict(
                            mode=mode,
                            seed=seed,
                            kind=kind,
                            passed=int(score_row(run)["passed"]),
                            exact=int(ref["answers"] == run["answers"]),
                            same_state=int(ref["final_state"] == run["final_state"]),
                            same_errors=int(ref["errors"] == run["errors"]),
                            before=ref["requests"],
                            after=run["requests"],
                            cover=stats["cover"],
                            directory=stats["direct"] + stats["bound_rosters"],
                        )
                    )
    write(out / "rotate.csv", rows)


def run(mode, out):
    launch = subprocess.Popen
    key = None

    def cases(part):
        nonlocal key
        for key in KINDS:
            t = make(key, 29500)
            yield "rotate", t["id"], t

    def start(cmd, *a, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [cmd[0], str(Path(__file__).resolve()), "--serve", key, *cmd[3:]]
        return launch(cmd, *a, **kw)

    with (
        patch.object(check, "cases", cases),
        patch.object(subprocess, "Popen", start),
        adapt(mode, out / f"{mode}-rotate.csv"),
    ):
        final19.main("shock", out / mode)


if __name__ == "__main__":
    if sys.argv[1] == "--serve":
        from exp_core.adapters import server

        t = make(sys.argv[2], 29500)
        del sys.argv[1:3]
        with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
            server.main()
    else:
        small(Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3:])
