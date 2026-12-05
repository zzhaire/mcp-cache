"""Offline headroom of per-case adaptation on the long-session pilot family.

The reference solution plays the agent (no cache, ``run_gold`` with BARE), so
every turn re-reads what it is asked: need labels are exact and so is whether
a value changed. Gates decide at each turn start which re-asked reads the host
stops vouching for (renew). Costs, per decision, as in ``gate_eval``:

  extra request : a renewed value was needed, still valid, and had not changed
  stale         : a value served from the cache had changed on the server
  (reads ahead are left out: the reference agent always calls what it needs)

Fixed gates: renew never / always (unified) / only on "again" (recheck, the
same as never here: pilot users never say it). Online gates learn the case's
drift from what reaches the server. The oracle picks, per case and in
hindsight, the cheapest fixed gate without stale values.

usage: .venv/bin/python scripts/long_pilot_eval.py <long_pilot.json>
"""
import collections
import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gate_eval as g  # noqa: E402
from data.lab_expect import BARE  # noqa: E402
from exp_core.lab.harness import run_gold  # noqa: E402
from exp_core.lab.domains import make_world  # noqa: E402
from ours.publication import asks_recheck, reasked  # noqa: E402


def reference_episodes(task):
    run = run_gold(copy.deepcopy(task), BARE)
    contract = make_world(copy.deepcopy(task)).contract()
    actions = []
    for turn, served in enumerate(run["served"]):
        for index, entry in enumerate(served):
            result = json.loads(entry["text"]) if entry["text"] else None
            actions.append({"turn": turn, "step": index, "name": entry["name"],
                            "arguments": entry["arguments"], "result": result})
    init = {"turns": task["turns"], "contract": contract, "family": task["family"],
            "agents": task.get("agents")}
    return list(g.episodes_from(task["id"], init, actions))


class Fixed:
    def __init__(self, mode):
        self.mode = mode

    def reset(self):
        pass

    def renew(self, ep):
        keys = reasked(ep["history"], ep["text"], ep["turn"])
        if self.mode == "always":
            return set(keys)
        if self.mode == "recheck" and asks_recheck(ep["text"]):
            return set(keys)
        return set()

    def observe(self, ep, server_reads):
        pass


class Online:
    """Per case and per tool: verify a re-asked value ``checks`` times; keep
    renewing a tool once it has been seen to change, stop once it has come back
    unchanged ``checks`` times in a row. Only reads that reached the server are
    observed: a cache hit says nothing about the server."""

    def __init__(self, checks=1):
        self.checks = checks

    def reset(self):
        self.changed, self.unchanged = set(), collections.Counter()

    def renew(self, ep):
        out = set()
        for key in reasked(ep["history"], ep["text"], ep["turn"]):
            tool = ep["history"][key]["name"]
            if tool in self.changed or self.unchanged[tool] < self.checks:
                out.add(key)
        return out

    def observe(self, ep, server_reads):
        for key in server_reads:
            tool = ep["history"][key]["name"]
            if ep["need"].get(key):
                self.changed.add(tool)
                self.unchanged[tool] = 0
            elif tool not in self.changed:
                self.unchanged[tool] += 1


class Backoff:
    """Adaptive freshness per case and tool: after a re-read that came back
    unchanged, wait twice as many re-asks before checking again (up to
    ``cap``); a change resets the wait to one."""

    def __init__(self, cap=8, start=1, sticky=False):
        self.cap, self.start, self.sticky = cap, start, sticky

    def reset(self):
        self.wait, self.since = collections.defaultdict(lambda: self.start), collections.Counter()

    def renew(self, ep):
        out = set()
        for key in reasked(ep["history"], ep["text"], ep["turn"]):
            tool = ep["history"][key]["name"]
            self.since[tool] += 1
            if self.since[tool] >= self.wait[tool]:
                out.add(key)
        return out

    def observe(self, ep, server_reads):
        for tool in {ep["history"][k]["name"] for k in server_reads}:
            changed = any(ep["need"].get(k) for k in server_reads
                          if ep["history"][k]["name"] == tool)
            if self.sticky and self.wait[tool] == 0:
                continue  # seen to drift in this case: always re-read
            self.wait[tool] = (0 if self.sticky else 1) if changed else min(self.cap, self.wait[tool] * 2)
            self.since[tool] = 0


def run_case(eps, gate):
    gate.reset()
    c = collections.Counter()
    for ep in eps:
        renew = gate.renew(ep)
        server = []
        for key, rec in ep["history"].items():
            if key not in ep["need"]:
                continue
            was_valid = g.valid(rec, ep)
            now_valid = was_valid and key not in renew
            changed = ep["need"][key]
            c["need"] += 1
            if now_valid:
                c["stale"] += changed
            else:
                server.append(key)
                c["server_reads"] += 1
                if was_valid and not changed:
                    c["extra_req"] += 1
        gate.observe(ep, server)
    return c


def main(path):
    doc = json.loads(Path(path).read_text())
    gates = {"never": Fixed("never"), "always (unified)": Fixed("always"),
             "recheck": Fixed("recheck"), "online k=1": Online(1), "online k=2": Online(2),
             "backoff cap4": Backoff(4), "backoff cap8": Backoff(8),
             "backoff cap2": Backoff(2), "sticky cap2": Backoff(2, sticky=True),
             "sticky cap4": Backoff(4, sticky=True)}
    fixed = ("never", "always (unified)", "recheck")
    rows = {}
    for task in doc["tasks"]:
        eps = reference_episodes(task)
        rows[task["id"]] = (task["family"], {name: run_case(eps, gate)
                                             for name, gate in gates.items()})
    by_family = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))
    oracle = collections.defaultdict(collections.Counter)
    for case, (family, res) in rows.items():
        for name, c in res.items():
            by_family[family][name].update(c)
        ok = [name for name in fixed if res[name]["stale"] == 0]
        best = min(ok or fixed, key=lambda name: (res[name]["stale"], res[name]["extra_req"]))
        oracle[family].update(res[best])
        oracle[family]["picked_" + best] += 1
    for family in sorted(by_family):
        print(family, f"({sum(1 for f, _ in rows.values() if f == family)} cases)")
        for name, c in by_family[family].items():
            print(f"   {name:18s} stale={c['stale']:3d} extra_req={c['extra_req']:3d} "
                  f"server_reads={c['server_reads']:3d} need={c['need']}")
        o = oracle[family]
        print(f"   {'oracle (per case)':18s} stale={o['stale']:3d} extra_req={o['extra_req']:3d} "
              f"server_reads={o['server_reads']:3d}  picks="
              + ",".join(f"{k[7:]}:{v}" for k, v in o.items() if k.startswith("picked_")))
    total = collections.defaultdict(collections.Counter)
    for family in by_family:
        for name, c in by_family[family].items():
            total[name].update(c)
        total["oracle (per case)"].update({k: v for k, v in oracle[family].items()
                                           if not k.startswith("picked_")})
    print("ALL")
    for name, c in total.items():
        print(f"   {name:18s} stale={c['stale']:3d} extra_req={c['extra_req']:3d} "
              f"server_reads={c['server_reads']:3d}")


if __name__ == "__main__":
    main(sys.argv[1])
