import json
import unittest
from route import routed
from focus import focused
from group_plan import prepare_group
from planning import SEP, prepare, ledger


def question(text):
    return {"role": "user", "content": text}


def reply(name="bank_get_balance", result=None):
    if result is None:
        result = {"balance": 201, "opaque": "PRIVATE"}
    return {"role": "tool", "content": json.dumps({"name": name, "result": result})}


def prompt(*messages):
    return (
        "bank_get_balance auth_login spotify__show_playlist_library page_limit"
        + SEP
        + json.dumps(messages)
    )


class Hints(unittest.TestCase):
    def test_route(self):
        q = question("Tell me the checking balance.")
        x = prompt(q)
        self.assertEqual(routed(x), prepare(x, "direct"))
        y = prompt(q, dict(role="runtime", content="bank_get_balance"))
        self.assertEqual(y, routed(y))
        z = prompt(question("Check the savings balance, then check it again."))
        self.assertEqual(routed(z), prepare(z, "plan"))
        all_accounts = prompt(
            question("List all accounts including checking and their balances.")
        )
        self.assertEqual(all_accounts, routed(all_accounts))
        self.assertEqual(
            routed(prompt(question("Give me all of that once more."))),
            prompt(question("Give me all of that once more.")),
        )

    def test_group(self):
        def build(*results):
            return "bank_list_accounts " + prompt(
                question("Balances of every bank account"), *results
            )

        a = reply(result={"account": "PRIVATE", "balance": 42})
        b = reply(result={"account": "other", "balance": 0})
        edited = prepare_group(build(a, b, a))
        self.assertIn("sequence this turn: 2", edited)
        self.assertNotIn("PRIVATE", edited.partition(SEP)[0])
        self.assertIn(
            "sequence this turn: 0", prepare_group(build(a, reply("bank_transfer")))
        )
        self.assertIn(
            "sequence this turn: 0",
            prepare_group(build(a, reply(result={"error": "expired"}))),
        )
        self.assertEqual(
            prepare_group(prompt(question("All account balances"))),
            prompt(question("All account balances")),
        )

    def test_named(self):
        x = prompt(question("Give me the checking balance."))
        self.assertIn("explicitly named", focused(x))
        y = prompt(question("Show all accounts including checking."))
        self.assertEqual(focused(y), y)

    def test_boundaries(self):
        x = prompt(
            question("Sign in and tell me the checking balance."),
            reply(),
            question("Tell me again."),
        )
        self.assertEqual(x, focused(x))
        for action in (
            reply("bank_transfer"),
            reply("auth_login"),
            reply(result={"error": "expired"}),
        ):
            x = prompt(question("Repeat."), reply(), action)
            self.assertEqual(x, focused(x))

    def test_order(self):
        x = prompt(question("Read the checking balance then read it again."), reply())
        self.assertIn("requested order", focused(x))
        self.assertNotIn("answer now", focused(x))

    def test_no_value_copy(self):
        x = prompt(question("Give me that once more."), reply())
        self.assertIn("answer now", focused(x))
        for y in (
            focused(x),
            *[prepare(x, a) for a in ("direct", "plan", "page", "ledger", "session")],
        ):
            self.assertEqual(x.partition(SEP)[2], y.partition(SEP)[2])
            self.assertNotIn("PRIVATE", y.partition(SEP)[0])
        self.assertEqual(ledger([reply("PRIVATE")]), "")

    def test_fallback(self):
        x = prompt(question("再查询余额。"))
        self.assertEqual(focused(x), x)
        self.assertEqual(prepare(x, "plan"), x)
        self.assertEqual(focused("unstructured"), "unstructured")
        y = prompt(question("Search the playlist."))
        self.assertIn("page_limit 20", focused(y))
        z = y.replace("page_limit", "")
        self.assertEqual(focused(z), z)
