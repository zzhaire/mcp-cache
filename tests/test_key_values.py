"""The per-value cap of the published values (codex review 2026-12-03, item 6):
a long text read by a tool was restated in full, whatever ``full_max_bytes``
said, and one long field pushed the short fields next to it out."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ours.publication import key_values  # noqa: E402

CAP = 1024


def size(value):
    return len(json.dumps(value).encode())


class Cap(unittest.TestCase):
    def test_a_long_text_is_left_out_not_cut_short(self):
        self.assertEqual(key_values("x" * 20000, CAP), {"_omitted": ["value"]})
        self.assertEqual(key_values("short", CAP), "short")
        self.assertEqual(key_values(7, CAP), 7)

    def test_a_long_field_does_not_push_out_the_short_ones(self):
        record = {"id": 1, "note": "y" * 3000, "balance": 5}
        self.assertEqual(key_values(record, CAP),
                         {"id": 1, "balance": 5, "_omitted": ["note"]})

    def test_a_list_of_texts_keeps_the_short_ones(self):
        self.assertEqual(key_values(["z" * 3000, "ok"], CAP), [{"_omitted": ["value"]}, "ok"])

    def test_nothing_comes_out_larger_than_the_cap(self):
        for value in ("é" * 2000, {"a": "b" * 5000}, [{"a": "c" * 900}] * 5,
                      {"k%d" % i: "v" * 100 for i in range(40)},
                      {"k%05d" % i: "v" * 100 for i in range(3000)}):
            self.assertLessEqual(size(key_values(value, CAP)), CAP)

    def test_many_fields_name_as_many_as_fit_and_count_the_rest(self):
        record = {"k%05d" % i: "v" * 100 for i in range(20000)}
        summary = key_values(record, CAP)
        self.assertLessEqual(size(summary), CAP)
        self.assertTrue(summary["_omitted"][-1].endswith(" more"))


if __name__ == "__main__":
    unittest.main()
