"""The suite fingerprint has to move when a selected case's task is rebuilt.

12-09 it did not: ``suite_sha256`` hashed the manifest only, while
``./run recon-build`` overwrites ``data/recon-*-tasks.json`` in place. Nine
runs then shared one ``(code, suite, run_config)`` triple across two different
suites -- the old and the rebuilt catalog family -- so a table keyed on those
hashes merged them without a warning, and no stored field could tell them
apart afterwards.
"""
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from exp_core import matrix  # noqa: E402

MANIFEST = ROOT / "data/smoke-v2-cases.json"


class SuiteFingerprint(unittest.TestCase):
    def setUp(self):
        self.directory = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.directory, ignore_errors=True)
        self.data = self.directory / "data"
        self.data.mkdir()
        for name in ("lab-tasks.json", "lab-heldout-tasks.json", "appworld-tasks.json",
                     "bfcl-tasks.json", "tau2-tasks.json"):
            source = ROOT / "data" / name
            if source.is_file():
                shutil.copy(source, self.data / name)
        for source in (ROOT / "data").glob("recon-*-tasks.json"):
            shutil.copy(source, self.data / source.name)
        self.document = json.loads(MANIFEST.read_text(encoding="utf-8"))
        self.cases = self.document["cases"]
        self.manifest_bytes = MANIFEST.read_bytes()

    def digest(self):
        return matrix.suite_sha256_for(self.manifest_bytes, self.cases, self.data)

    def rewrite(self, path, change):
        tasks = json.loads(path.read_text(encoding="utf-8"))
        changed = False
        for task in tasks:
            if change(task):
                changed = True
                break
        self.assertTrue(changed, f"no task to change in {path.name}")
        path.write_text(json.dumps(tasks, ensure_ascii=False), encoding="utf-8")

    def test_rebuilding_a_selected_task_moves_the_fingerprint(self):
        """The 12-09 failure, as a test: the manifest is untouched, the world is not."""
        before = self.digest()
        selected = self.cases[0]["task_id"]
        found = [path for path in self.data.glob("recon-*-tasks.json")
                 if selected in path.read_text(encoding="utf-8")]
        self.assertTrue(found, f"{selected} is in no recon task file")

        def lengthen(task):
            if task["id"] != selected:
                return False
            # What ./run recon-build did on 12-09: the catalog family went from
            # two user turns to four.
            task["gold"] = list(task.get("gold") or []) + [{"steps": []}]
            return True

        self.rewrite(found[0], lengthen)
        self.assertNotEqual(before, self.digest(),
                            "a rebuilt task of a selected case left the fingerprint put")

    def test_an_unselected_task_leaves_the_fingerprint_alone(self):
        """Only the selection goes in, so an unrelated rebuild keeps resume valid:
        ``run_config_sha256`` carries the suite hash, and a moved hash would
        re-run every paid model call."""
        before = self.digest()
        selected = {case["task_id"] for case in self.cases}

        def lengthen(task):
            if task["id"] in selected:
                return False
            task["gold"] = list(task.get("gold") or []) + [{"steps": []}]
            return True

        for path in sorted(self.data.glob("recon-*-tasks.json")):
            self.rewrite(path, lengthen)
        self.assertEqual(before, self.digest(),
                         "an unrelated task file moved the fingerprint")

    def test_the_two_smoke_suites_no_longer_collide(self):
        """smoke-v2 and smoke-v3 name different cases; their fingerprints differ.

        The old hash gave the v2 ablations and the v3 ablations one identity.
        """
        other = ROOT / "data/smoke-v3-cases.json"
        document = json.loads(other.read_text(encoding="utf-8"))
        self.assertNotEqual(
            matrix.suite_sha256_for(self.manifest_bytes, self.cases, self.data),
            matrix.suite_sha256_for(other.read_bytes(), document["cases"], self.data))

    def test_a_row_records_its_own_task_digest(self):
        """So one row can be checked against the suite it claims."""
        table = matrix.load_task_table(self.data, {"lab"})
        task = table["lab"][self.cases[0]["task_id"]]
        self.assertEqual(matrix.task_sha256(task), matrix.task_sha256(dict(task)),
                         "the digest must not depend on key order")
        self.assertNotEqual(matrix.task_sha256(task),
                            matrix.task_sha256({**task, "gold": []}))


if __name__ == "__main__":
    unittest.main()
