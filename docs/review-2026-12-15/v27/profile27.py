"""Check private identity refresh at ordinary dispatch time, including changes before later steps."""

from payment27 import (
    original,
    AppWorldDomain,
    sys,
    subprocess,
    Path,
    deepcopy,
    patch,
    check,
    adapt,
    final19,
    SOURCE,
    SECRET,
)

KINDS = ("quiet", "at_turn", "within", "after_auth")


def fixture(kind):
    src = next(t for s, k, t in original("transfer") if "60d0" in k and "combo" in k)
    t = {k: deepcopy(src[k]) for k in ("domain", "source", "apps", "initial", "email")}
    d = AppWorldDomain(t)
    before = d.call(SOURCE, {})["first_name"]
    after = "Nora" if before != "Nora" else "Sasha"
    e = dict(
        kind="set",
        app="supervisor",
        model="Supervisor",
        where={"email": t["email"]},
        field="first_name",
        value=after,
    )
    if kind == "at_turn":
        e["at_turn"] = 1
    else:
        e["after_call"] = dict(tool=SECRET if kind == "after_auth" else SOURCE, nth=1)
    steps = [[dict(name=SOURCE, arguments={}, **{"as": "p"})]]
    if kind == "after_auth":
        steps = deepcopy(src["gold"][1]["steps"][:3])
    g = dict(
        steps=steps, answer="{p[first_name]}" if kind != "after_auth" else "Ready."
    )
    h = dict(
        steps=[[dict(name=SOURCE, arguments={}, **{"as": "p"})]],
        answer="{p[first_name]}",
    )
    if kind == "within":
        g["steps"].append(h["steps"][0])
        goals = ["Read my profile twice and tell me my first name on the second read."]
        seq = [g]
    else:
        goals = [
            "Prepare my sign-in." if kind == "after_auth" else "What is my first name?",
            "Check my profile again. What is my first name?",
        ]
        seq = [g, h]
    t.update(
        id="profile-" + kind,
        family="diagnostic",
        events=[] if kind == "quiet" else [e],
        faults=[],
        turns=goals,
        gold=seq,
        expected=dict(
            answers=[
                dict(turn=len(seq) - 1, contains=[before if kind == "quiet" else after])
            ],
            write_log=[],
        ),
    )
    return t


def run(mode, out):
    kind = None
    launch = subprocess.Popen

    def tasks(p):
        nonlocal kind
        for kind in KINDS:
            t = fixture(kind)
            yield "profile", t["id"], t

    def start(cmd, *args, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [cmd[0], str(Path(__file__).resolve()), "--serve", kind, *cmd[3:]]
        return launch(cmd, *args, **kw)

    with (
        patch.object(check, "cases", tasks),
        patch.object(subprocess, "Popen", start),
        adapt(mode, out / f"{mode}-profile.csv"),
    ):
        final19.main("shock", out / mode)


if __name__ == "__main__":
    from exp_core.adapters import server

    t = fixture(sys.argv[2])
    del sys.argv[1:3]
    with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
        server.main()
