"""``publish.serve_hits``: the disclosure-only arm.

The method avoids a server request in two different ways - the store answers
a read itself, and the published block carries the value so the agent never
asks. The 2026-12-09 review asked for those two halves on their own, so
``publish.serve_hits = false``
(`configs/experiments/exp4-disclose-only.json`) keeps storing and publishing
read results but stops the store from answering: whatever the agent does ask
for goes to the server. Its pair is
`configs/experiments/exp4-cache-only.json`, which keeps the store answering
and takes the block away (``publish.read_results``/``operations``).

Only M2 read hits are affected; the tool catalog (M1), sign-ins (M3) and
refused writes (M4) keep working, so the two arms differ from the main arm in
one knob each and nothing else.

There are two such pairs (2026-12-10). The ``_plain`` one is written against
the bare ``unified_team`` that ``configs/full-v6.json`` runs, and that is the
pair the paper reports; the one named above is written against
``exp3-ours-ttl8``, and docs/combo-results.md reproduces its combo table from
it. A pair only splits the arm it was written against: measured against the
other reference it carries three extra parameters.
"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from exp_core.runtime import AccessFailure  # noqa: E402
from exp_core.scheduler import Scheduler  # noqa: E402
from exp_core.scheduler_policy import resolve  # noqa: E402
from ours.publication import collect_results  # noqa: E402
from test_scheduler import counter, meta  # noqa: E402

ARMS = ROOT / "configs" / "experiments"


def arm(name):
    return resolve(json.loads((ARMS / f"{name}.json").read_text())["scheduler"])


def read_twice(policy, name="r"):
    """``(fetches, hits)`` for the same read made twice in one scope."""
    runtime, log = Scheduler(policy), []
    for _ in range(2):
        runtime.call(name, {}, counter(log), readonly=True, scope="s", meta=meta())
    return len(log), runtime.stats["M2_hits"], runtime


class ServeHits(unittest.TestCase):
    def test_the_main_arm_answers_the_second_read_from_the_store(self):
        fetches, hits, _ = read_twice(arm("exp3-ours-ttl8"))
        self.assertEqual((fetches, hits), (1, 1))

    def test_the_disclosure_only_arm_sends_both_reads_to_the_server(self):
        fetches, hits, _ = read_twice(arm("exp4-disclose-only"))
        self.assertEqual((fetches, hits), (2, 0))

    def test_the_read_is_still_stored_and_still_published(self):
        """The point of the arm: the value is in the block, just not served."""
        _, _, runtime = read_twice(arm("exp4-disclose-only"))
        items, used, identities = collect_results(runtime, "s", 8192)
        self.assertEqual([item["name"] for item in items], ["r"])
        self.assertTrue(used and identities)

    def test_the_cache_only_arm_serves_the_hit_and_publishes_nothing(self):
        policy = arm("exp4-cache-only")
        fetches, hits, runtime = read_twice(policy)
        self.assertEqual((fetches, hits), (1, 1))
        self.assertFalse(policy["publish"]["read_results"])
        self.assertFalse(policy["publish"]["operations"])

    def test_a_refused_write_is_still_replayed_without_hits(self):
        """M4 is not part of the knob: the second attempt is still held back."""
        runtime, log = Scheduler(arm("exp4-disclose-only")), []

        def refuse():
            log.append(1)
            raise AccessFailure("business_error", outcome="not_executed")

        for _ in range(2):
            with self.assertRaises(AccessFailure):
                runtime.call("w", {"x": 1}, refuse, readonly=False, scope="s",
                             operation_id="op", meta=meta(fresh=None))
        self.assertEqual(len(log), 1)

    def one_knob(self, main, pairs):
        for name, keys in pairs:
            with self.subTest(arm=name):
                other = arm(name)
                differ = {key for key in set(main) | set(other)
                          if main.get(key) != other.get(key)}
                self.assertEqual(differ, {"publish"})
                changed = {key for key in set(main["publish"]) | set(other["publish"])
                           if main["publish"].get(key) != other["publish"].get(key)}
                self.assertEqual(changed, keys)

    def test_each_arm_differs_from_the_main_arm_in_its_own_knob(self):
        """The ttl8 pair, which docs/combo-results.md reports its combo table from."""
        self.one_knob(arm("exp3-ours-ttl8"),
                      (("exp4-disclose-only", {"serve_hits"}),
                       ("exp4-cache-only", {"read_results", "operations"})))

    def test_the_plain_pair_differs_from_the_bare_preset_in_one_knob(self):
        """The pair the paper reports (2026-12-10).

        The Ours arm is the bare ``unified_team`` that ``configs/full-v6.json``
        runs, not ``exp3-ours-ttl8``, so A needs a pair written against it: the
        ttl8 pair above differs from the bare preset in three parameters as
        well (``failure_ttl`` 8, block 4096/12), which would land in the split
        between the caching half and the disclosing half. Both pairs stay -
        each is the one-knob split of its own reference arm.
        """
        main = resolve("unified_team")
        self.one_knob(main,
                      (("exp4-disclose-only-plain", {"serve_hits"}),
                       ("exp4-cache-only-plain", {"read_results", "operations"})))

    def test_the_covered_arm_differs_in_covered_alone(self):
        self.one_knob(resolve("unified_team"),
                      (("exp4-covered-plain", {"covered"}),))

    def test_the_server_cache_arm_leaves_the_scheduler_alone(self):
        """The 2x2 asks whether a server-side response cache adds to the host
        store. If that arm also moved a scheduler knob, the cell would answer
        two questions at once, so its policy has to be the main arm's, word for
        word; the only difference is ``server_cache_ttl``, which is arm-level.
        """
        spec = json.loads((ARMS / "exp4-srvcache-plain.json").read_text())
        self.assertEqual(resolve(spec["scheduler"]), resolve("unified_team"))
        self.assertEqual(spec["server_cache_ttl"], 3600)

    def test_the_two_pairs_do_not_share_a_reference(self):
        """A regression guard: 2026-12-10 the ttl8 pair was briefly rewritten
        against the bare preset, which silently moved what the combo table's A
        rows measure. The two references differ in exactly these three."""
        bare, tuned = resolve("unified_team"), arm("exp3-ours-ttl8")
        self.assertEqual(bare["recovery"]["failure_ttl"], 4)
        self.assertEqual(tuned["recovery"]["failure_ttl"], 8)
        self.assertEqual((bare["publish"]["budget_bytes"], bare["publish"]["max_items"]),
                         (8192, 24))
        self.assertEqual((tuned["publish"]["budget_bytes"], tuned["publish"]["max_items"]),
                         (4096, 12))


if __name__ == "__main__":
    unittest.main()
