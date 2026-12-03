"""The algorithm was frozen for the ACL 2027 runs (configs/freeze.json).

A change to any file that decides what a method does, or to any scheduler
preset, fails here. If the change is meant, record it with
``./run freeze --reason "..."`` and rerun what it affects."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from exp_core import freeze  # noqa: E402


class Frozen(unittest.TestCase):
    def test_nothing_that_decides_a_method_changed_since_the_freeze(self):
        changed = freeze.differences()
        self.assertEqual(changed, [], "\n".join(
            f"{kind} {name} changed since the freeze" for kind, name, _, _ in changed))

    def test_every_listed_file_exists(self):
        for name in freeze.files():
            self.assertTrue((ROOT / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
