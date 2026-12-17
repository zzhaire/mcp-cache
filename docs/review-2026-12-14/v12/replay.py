from pathlib import Path
import sys, json, hashlib
from collections import Counter
from unittest.mock import patch
from bulk import Batch, LIB, ONE, MANY, ALBUM

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v11"))
import local
from local import check, TurnScript, read, write
from exp_core.lab.domains.appworld import api_docs


def run(part, mode, folder, pilot=False):
    schema = api_docs("spotify")
    assert (
        schema["search_songs"]["response_schemas"]["success"][0]
        == schema["show_song"]["response_schemas"]["success"]
    )
    data = {}
    methods = check.comp.runner.MCP
    tool = methods.tool
    measure = check.comp.measure
    nxt, record = TurnScript.next_calls, TurnScript.record
    counts = Counter()
    digest = None
    steps = 0

    def count(self, name, args, control=False):
        if not control:
            counts[args["name"] if name == "invoke" else name] += 1
        return tool(self, name, args, control)

    def measured(arm, suite, k, t, p):
        nonlocal digest, steps
        digest = hashlib.sha256()
        steps = 0
        counts.clear()
        r = measure(arm, suite, k, t, p)
        assert (
            sum(n for k, n in counts.items() if k not in ("pages", "album", "fallback"))
            == r["requests"]
        )
        data[k] = dict(
            logical_sha=digest.hexdigest(),
            steps=steps,
            **{f: counts[f] for f in ("pages", "album", "fallback", LIB, ONE, MANY)},
        )
        return r

    def step(script):
        nonlocal steps
        steps += 1
        if not hasattr(script, "batch"):
            script.batch = Batch(mode)
        return script.batch.plan(nxt(script))

    def save(script, calls, results):
        b = script.batch
        real, values, retry = b.restore(calls, results)
        counts.update(b.stats)
        b.stats.clear()
        for c, r in zip(real, values, strict=True):
            if c["name"] in (LIB, ONE, ALBUM):
                digest.update(
                    json.dumps([c, r], sort_keys=True, separators=(",", ":")).encode()
                )
        record(script, real, values)
        if retry:
            script.queue.insert(0, (retry, False))

    cases = check.cases

    def subset(part):
        for row in cases(part):
            if not pilot or "c901732" in row[1]:
                yield row

    out = folder / mode
    with (
        patch.object(check, "cases", subset),
        patch.object(check.comp, "measure", measured),
        patch.object(methods, "tool", count),
        patch.object(TurnScript, "record", save),
        patch.object(TurnScript, "next_calls", step),
    ):
        local.run(part, "shared", out)
    rows = read(out / (part + "-shared.csv"))
    write(
        folder / f"{part}-{mode}.csv",
        [dict(r, mode=mode, **data[r["case"]]) for r in rows],
    )


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2], Path(sys.argv[3]), len(sys.argv) > 4)
