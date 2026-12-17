"""Independent wire and turn audit. Do not store credentials, arguments, or answers."""

import sys, json, hashlib
from collections import Counter
from pathlib import Path
from unittest.mock import patch
from contextlib import nullcontext
from exp_core.adapters.server import auth_partition
from related29 import run, MCP, write
import related_work.merchant.answer_cache as ac


def audit(variant, part, out):
    configs = {
        "fastmcp": {},
        "catalog": {"server_cache_ttl": 0},
        "calls": {"server_list_cache_ttl": 0},
    }
    mode = "rw_fastmcp" if variant in configs else "rw_merchant"
    policy = configs.get(variant)
    call = MCP.tool
    details = []
    bytool = []
    hits = []

    def send(m, n, args, control=False):
        nonlocal now, version
        r = call(m, n, args, control)
        if n == "benchmark_init":
            contract.clear()
            contract.update(r["contract"])
            seen.clear()
            kinds.clear()
            stats.clear()
            starts.clear()
            now = version = 0
        elif n == "lab_advance":
            now, version = r["now"], r["catalog_version"]
            starts.add(args["turn"])
        if control or mode != "rw_fastmcp":
            return r
        listing = n == "lab_list_tools"
        assert listing or n == "invoke"
        name = n if listing else args["name"]
        ttl = (
            policy.get("server_list_cache_ttl", 300)
            if listing
            else policy.get("server_cache_ttl", 3600)
        )
        key = (
            auth_partition(args.get("credentials")),
            name,
            hashlib.sha256(
                json.dumps(args.get("arguments", {}), sort_keys=True).encode()
            ).digest(),
        )
        hit = now < seen.get(key, -1)
        if hit:
            stats["list_hits" if listing else "hits"] += 1
            kind = "list" if listing else contract.get(name, {}).get("kind", "other")
            kinds[name, kind] += 1
            if listing and r["version"] != version:
                stats["old_list"] += 1
        elif listing or r.get("ok"):
            seen[key] = now + ttl
        return r

    def observe(t, r):
        k = t["id"]
        for f in ("hits", "list_hits"):
            assert int(r["server_cache"][f]) == stats[f], (
                k,
                f,
                r["server_cache"],
                stats,
            )
        turns = len(t["turns"])
        group = {i: g[-1] for g in t.get("parallel", []) for i in g}
        assert starts == {group.get(i, i) for i in range(turns)}, (k, starts)
        err = Counter((i["tool"], i["kind"]) for i in r["delivery"]["stale"])
        for name, kind in kinds:
            bytool.append(
                dict(
                    case=k,
                    tool=name,
                    kind=kind,
                    hits=kinds[name, kind],
                    stale=err[name, "stale"],
                    revoked=err[name, "after_revocation"],
                )
            )
        fail = [c["check"] for c in r["oracle"]["checks"] if not c["ok"]]
        for e in r["answer_cache_events"]:
            i = e["turn"]
            hits.append(
                dict(
                    case=k,
                    turn=i,
                    category=e["class"],
                    hit=int(e["hit"]),
                    failed_answer=int("answer turn " + str(i) in fail),
                    judge=e.get("judge", ""),
                )
            )
        details.append(
            dict(
                case=k,
                turns=turns,
                model_calls=r["model_calls"],
                hits=stats["hits"],
                list_hits=stats["list_hits"],
                old_list=stats["old_list"],
                writes=sum(v for (_, kind), v in kinds.items() if kind == "write"),
                login=sum(v for (n, _), v in kinds.items() if n == "auth_login"),
                answer_hits=r["answer_cache_hits"],
                failed_checks=len(fail),
            )
        )
        write(out / "details.csv", details)
        if hits:
            write(out / "turns.csv", hits)
        if bytool:
            write(out / "bytool.csv", bytool)

    now = version = 0
    stats = Counter()
    kinds = Counter()
    seen = {}
    contract = {}
    starts = set()
    ctx = nullcontext()
    if variant == "guarded":
        from guard30 import guarded

        ctx = patch.object(ac, "classify", guarded)
    if variant == "aligned":
        import legacy30

        ctx = patch.object(ac, "classify", legacy30.classify)
    # Preserve the earlier temporal parser only in the ablation arms.
    time_context = (
        nullcontext()
        if variant == "temporal"
        else patch.object(ac, "temporal_text", lambda x: x or "")
    )
    with patch.object(MCP, "tool", send), ctx, time_context:
        run(mode, part, out, observe, policy)


if __name__ == "__main__":
    audit(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
