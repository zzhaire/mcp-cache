"""Post-task prefix replay on a fresh in-process copy; never used by the planner."""

from copy import copy, deepcopy
from pathlib import Path
from unittest.mock import patch
from exp_core.lab.domains import make_world
from exp_core.runner import MCP
from trial16 import write
import run27, sys


def replay(t, events, case):
    world = make_world(deepcopy(t))
    apps = set()
    users = {}
    public = set()
    checks = []
    paid = 0
    event = None
    occupied = False
    commits = 0
    logouts = 0
    versions = set()
    grants = {}
    needed = seen = 0
    distinct = set()
    live_only = 0
    contract = world.contract()
    for name, args, control, success, code, replayed in events:
        if name == "lab_advance":
            old = world.now
            world.advance(**args)
            if world.now > old:
                event = dict(at_time=world.now)
                occupied = False
        elif name == "lab_note":
            world.note(**args)
            event = dict(
                after_call=dict(tool=args["name"], nth=world.logical[args["name"]])
            )
            occupied = False
        elif not control:
            paid += 1
            if name == "lab_list_tools":
                versions.add(world.catalog(**args)["version"])
                # A private catalog can make a missing sign-in visible.
                if world.catalog_private:
                    occupied = True
                continue
            assert name == "invoke"
            n = args["name"]
            spec = contract[n]
            app = spec["principal"]
            if app and success:
                # Optimistic login placement. Delay each grant to its first successful use,
                # allow paid renewals only on expiry/revocation and ignore logout costs here.
                for e in world.applied_events[seen:]:
                    if e["kind"] == "expire_session":
                        grants = {k: v for k, v in grants.items() if k[0] != e["app"]}
                seen = len(world.applied_events)
                token = world._valid(args["credentials"][app])
                assert token and token["user"] == users[app]
                who = (app, token["user"])
                apps.add(who)
                if world.now >= grants.get(who, -1):
                    needed += 1
                    grants[who] = world.now + world.session_ttl_s
            if success and n == "auth_login":
                user = args["arguments"]
                users[user["app"]] = user["username"]
            if success and n == "auth_logout":
                logouts += 1
            if success and n in ("ref_get_rate", "ref_list_currencies"):
                public.add((n, args["arguments"].get("currency")))
            if success and n == "spotify__show_song":
                distinct.add(args["arguments"]["song_id"])
            if spec["kind"] == "read" and app and success:
                # A branch is valid only if no other application request intervened,
                # the trigger is fresh and the normal visible version would be identical.
                denied = False
                same = False
                if event and not occupied:
                    alt = copy(world)
                    alt.tokens = deepcopy(world.tokens)
                    alt.sessions = deepcopy(world.sessions)
                    alt.events = [dict(event, kind="expire_session", app=app)]
                    alt.applied_events = []
                    alt._check_task()
                    assert alt._apply_due() == ["expire_session"]
                    same = alt.catalog_version == world.catalog_version
                    if same:
                        assert not alt._valid((args.get("credentials") or {}).get(app))
                        refused = alt.invoke(**args)
                        denied = refused.get("error_code") == "unauthorized"
                if not denied and n == "bank_get_balance":
                    live_only += 1
                checks.append(
                    dict(
                        case=case,
                        ordinal=paid,
                        tool=n,
                        trigger=next(iter(event)) if event else "",
                        intervening=int(occupied),
                        same_version=int(same),
                        denied=int(denied),
                    )
                )
            value = world.invoke(**args)
            assert (success, code, replayed) == (
                value["ok"],
                value.get("error_code", ""),
                bool(value.get("replayed")),
            ), (case, paid, n, code, value.get("error_code"))
            if success and spec["kind"] == "write" and not replayed:
                commits += 1
            occupied = True
    base = dict(
        case=case,
        requests=paid,
        windows=len(checks),
        demonstrated=sum(c["denied"] for c in checks),
        principals=len(apps),
        reference_keys=len(public),
        writes=commits,
        logout=logouts,
        versions=len(versions),
        min_grants=needed,
        committed=len(world.writes),
        extra_live=live_only,
        songs=len(distinct),
    )
    return base, checks


def run(part, out):
    measure = run27.run26.runner22.check.comp.measure
    tool = MCP.tool
    totals = []
    tests = []
    buf = []

    def observe(m, n, a, control=False):
        v = tool(m, n, a, control)
        if (
            n in ("lab_advance", "lab_note", "lab_list_tools")
            or n == "invoke"
            and not control
        ):
            buf.append(
                (
                    n,
                    deepcopy(a),
                    control,
                    v.get("ok", True),
                    v.get("error_code", ""),
                    bool(v.get("replayed")),
                )
            )
        return v

    def evaluate(arm, s, k, t, path):
        buf.clear()
        result = measure(arm, s, k, t, path)
        if s != "probe":
            row, c = replay(t, buf, k)
            assert row["requests"] == result["requests"]
            totals.append(row)
            tests.extend(c)
        buf.clear()
        return result

    with (
        patch.object(MCP, "tool", observe),
        patch.object(run27.run26.runner22.check.comp, "measure", evaluate),
    ):
        run27.run("verified", part, out)
    write(out / f"windows-{part}.csv", tests)
    write(out / f"cost-{part}.csv", totals)


if __name__ == "__main__":
    run(sys.argv[1], Path(sys.argv[2]))
