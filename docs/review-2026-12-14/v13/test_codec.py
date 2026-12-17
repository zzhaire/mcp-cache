import sys, json, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from exact import encode, decode, PREFACE


def tool(v, name="bank_get_balance"):
    return dict(role="tool", content=json.dumps(dict(name=name, result=v)))


class Codec(unittest.TestCase):
    def test_changed(self):
        msgs = [tool(dict(account="a", balance=n)) for n in (11, 12, 11)]
        packed, n, _ = encode(msgs, {"bank_get_balance"})
        self.assertEqual(n, 1)
        self.assertEqual(decode(packed), msgs)
        self.assertEqual(encode(msgs[-1:], {"bank_get_balance"})[1], 0)

    def test_protected(self):
        msgs = [
            tool({"password": "fake"}),
            tool({"error": "unauthorized"}),
            tool({"id": 2}, "write"),
        ]
        self.assertEqual(encode(msgs, {"bank_get_balance"})[0], msgs)

    def test_types(self):
        msgs = [tool({"value": x}) for x in (True, 1, 1.0, "1")]
        self.assertEqual(encode(msgs, {"bank_get_balance"})[1], 0)

    def test_index(self):
        for i in (-1, 0, 6):
            with self.assertRaises(ValueError):
                decode([{"tools": [i]}])

    def test_current_disclosure(self):
        rows = [dict(call="rate", arguments={"key": "a"}, values={"rate": 0.7})]
        msgs = [
            dict(
                role="runtime",
                content=PREFACE + json.dumps(rows, separators=(",", ":")) + " suffix",
            )
        ]
        packed, n, p = encode(msgs, set())
        self.assertEqual((n, p), (0, 1))
        self.assertEqual(decode(packed), msgs)

    def test_history_stays_local(self):
        a = tool({"x": "one"})
        b = tool({"x": "one"}, "another")
        msgs = [a, dict(role="user", content="What about B?"), b]
        packed, n, _ = encode(msgs, {"bank_get_balance", "another"})
        self.assertEqual(n, 0)
        self.assertEqual(decode(packed), msgs)


if __name__ == "__main__":
    unittest.main()
