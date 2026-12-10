"""Triggered plan update on a deterministic read-only workload shift."""

from collections import Counter, defaultdict
import json
import subprocess
import tempfile
from borrow_pilot import OUT, PLAN, harness, runner

NAMES = ("shop_get_item", "ref_list_currencies")


def replan(windows):
    prompt = (
        "Choose which of the two read tools should bypass result caching under the "
        "observed memory pressure. Output only JSON with one key bypass containing "
        "a list of tool names. Preserve existing freshness/security bounds. You "
        "see only past 24-request windows.\n" + json.dumps(windows)
    )
    (OUT / "shift-input.txt").write_text(prompt)
    reply = subprocess.run(
        [
            "claude",
            "-p",
            "--model",
            "haiku",
            "--tools",
            "",
            "--no-session-persistence",
            "--output-format",
            "json",
        ],
        input=prompt,
        text=True,
        capture_output=True,
        check=True,
        cwd=tempfile.gettempdir(),
        timeout=90,
    )
    raw = json.loads(reply.stdout)
    (OUT / "shift-response.json").write_text(json.dumps(raw))
    text = raw["result"]
    bypass = json.loads(text[text.index("{") : text.rindex("}") + 1])["bypass"]
    assert isinstance(bypass, list) and all(n in NAMES for n in bypass)
    return set(bypass)


def simulate(mode):
    policy = runner.resolve_policy("ours", {"scheduler": "unified_team"})
    policy["scheduler"]["capacity"]["max_entries"]["M2"] = 4
    host = harness.build_runtime(policy, clock=lambda: 0)
    windows, bypass, trigger = [], set(), None
    backend_calls = 0
    for w in range(8):
        keys, count = defaultdict(set), Counter()
        before = backend_calls
        for j in range(24):
            i = 24 * w + j
            hot = j % 6 == 0
            name = NAMES[1] if hot else NAMES[0]
            sku = 0 if w < 2 else i
            args = {} if hot else {"sku": str(sku)}
            value = ["USD", "EUR"] if hot else {"sku": sku, "category": "office"}
            keys[name].add(json.dumps(args))
            count[name] += 1

            def fetch():
                nonlocal backend_calls
                backend_calls += 1
                return value

            host.advance_step()
            if name in bypass:
                result = fetch()
            else:
                result = host.call(
                    name,
                    args,
                    fetch,
                    readonly=True,
                    scope="pilot",
                    meta={"fresh_class": PLAN[name]["fresh_class"]},
                )
            assert result == value
        misses = backend_calls - before
        hit = 1 - misses / 24
        windows.append(
            dict(
                window=w + 1,
                hit=hit,
                requests=misses,
                occupancy=host.usage()["M2"]["entries"] / 4,
                tools={
                    n: dict(calls=count[n], distinct_args=len(keys[n])) for n in NAMES
                },
            )
        )
        # Trigger after material loss of hits at capacity. One planning call per run.
        if (
            mode != "fixed"
            and trigger is None
            and w
            and windows[-2]["hit"] - hit >= 0.25
            and windows[-1]["occupancy"] >= 0.75
        ):
            if mode == "adaptive":
                bypass = replan(windows)
            else:
                bypass = {
                    n for n in NAMES if count[n] >= 4 and len(keys[n]) == count[n]
                }
            trigger = w + 1
            # Existing read entries from disabled tools are no longer used.
    return dict(
        requests=backend_calls,
        windows=windows,
        trigger_after=trigger,
        bypass=sorted(bypass),
    )


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "shift.json").write_text(
        json.dumps({m: simulate(m) for m in ("fixed", "adaptive", "rule")}, indent=2)
    )
