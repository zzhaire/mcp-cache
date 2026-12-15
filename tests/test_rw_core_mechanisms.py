"""The related-work baselines as core mechanisms on the shared host (2026-12-12)."""
import hashlib
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from exp_core.adapters.server import ResponseCache, auth_partition
from exp_core.methods import resolve_arm, METHOD_INFO
from related_work.gateway import retrieval
from related_work.merchant import answer_cache


class BagEmbedder:
    """Deterministic stand-in for the encoder: hashed bag of words, unit length."""

    def encode(self, texts, instruction=None):
        rows = []
        for text in texts:
            vector = np.zeros(64, dtype="float32")
            for word in retrieval.sparse_tokens(text):
                vector[int(hashlib.md5(word.encode()).hexdigest(), 16) % 64] += 1
            norm = np.linalg.norm(vector)
            rows.append(vector / norm if norm else vector)
        return np.stack(rows)


class FixedJudge:
    def __init__(self, score):
        self.score = score
        self.calls = 0

    def scores(self, instruction, query, documents):
        self.calls += 1
        return [self.score for _ in documents]


def tool(name, description, parameters=()):
    return {"name": name, "description": description,
            "parameters": {"type": "object",
                           "properties": {p: {"type": "string"} for p in parameters},
                           "required": list(parameters)}}


TOOLS = [
    tool("auth_login", "Sign in to an app.", ["app", "username", "password"]),
    tool("bank_list_accounts", "List the user's bank accounts (id and owner)."),
    tool("bank_get_balance", "Current balance of one account.", ["account"]),
    tool("bank_transfer", "Move money between two accounts.", ["source", "target", "amount"]),
    tool("shop_list_items", "List the shop's items (sku and name)."),
    tool("shop_get_price", "Current unit price of one item.", ["sku"]),
] + [tool(f"archive_lookup_{i:02d}", f"Look up one record in archive volume {i:02d}.",
          ["record"]) for i in range(20)]
CONTRACT = {
    "auth_login": {"app": "auth", "kind": "login", "principal": None},
    "bank_list_accounts": {"app": "bank", "kind": "read", "principal": "bank"},
    "bank_get_balance": {"app": "bank", "kind": "read", "principal": "bank"},
    "bank_transfer": {"app": "bank", "kind": "write", "principal": "bank"},
    "shop_list_items": {"app": "shop", "kind": "read", "principal": "shop"},
    "shop_get_price": {"app": "shop", "kind": "read", "principal": "shop"},
    **{f"archive_lookup_{i:02d}": {"app": "archive", "kind": "read", "principal": None}
       for i in range(20)},
}


class FastMCPCacheTest(unittest.TestCase):
    def test_list_is_cached_per_caller_and_expires(self):
        cache = ResponseCache(3600, 300)
        alice = auth_partition({"bank": "token-a"})
        cache.put_list({"version": "v1"}, 0, alice)
        self.assertEqual(cache.get_list(299, alice), {"version": "v1"})
        self.assertIsNone(cache.get_list(299, auth_partition({"bank": "token-b"})))
        self.assertIsNone(cache.get_list(300, alice))

    def test_calls_partitioned_by_caller_and_writes_cached_too(self):
        cache = ResponseCache(3600, 300)
        mine, anonymous = auth_partition({"bank": "t"}), auth_partition(None)
        self.assertEqual(anonymous, "__anonymous__")
        cache.put("bank_transfer", {"amount": 5}, {"ok": True, "value": "tx-1"}, 0, mine)
        self.assertEqual(cache.get("bank_transfer", {"amount": 5}, 10, mine)["value"], "tx-1")
        self.assertIsNone(cache.get("bank_transfer", {"amount": 5}, 10, anonymous))

    def test_list_cache_off_without_ttl(self):
        cache = ResponseCache(3600)
        cache.put_list({"version": "v1"}, 0)
        self.assertIsNone(cache.get_list(1))


class GatewayRetrievalTest(unittest.TestCase):
    def test_rrf_sums_reciprocal_ranks(self):
        self.assertEqual(retrieval.rrf([["a", "b"], ["b", "c"]], k=20), ["b", "a", "c"])

    def test_sparse_tokens_split_identifiers_and_drop_stop_words(self):
        self.assertEqual(retrieval.sparse_tokens("getUserBalance of the bank_account"),
                         ["user", "balance", "bank", "account"])

    def test_prerequisites_are_sign_in_and_producer(self):
        needs = retrieval.prerequisite_map(TOOLS, CONTRACT)
        self.assertEqual(needs["bank_get_balance"], ["auth_login", "bank_list_accounts"])
        self.assertEqual(needs["shop_get_price"], ["auth_login", "shop_list_items"])
        self.assertEqual(retrieval.chain("bank_get_balance", needs),
                         ["auth_login", "bank_list_accounts"])

    def test_search_returns_top_k_then_chains(self):
        index = retrieval.ToolIndex(TOOLS, CONTRACT, embedder=BagEmbedder(), top_k=2)
        names = index.search("what is the balance of my bank account")
        self.assertIn("bank_get_balance", names[:2])
        self.assertIn("auth_login", names)
        self.assertIn("bank_list_accounts", names)
        self.assertLess(len(names), len(TOOLS))
        again = index.search("What is the balance of my  bank account")
        self.assertEqual(again, names)
        self.assertEqual(index.stats["lru_hits"], 1)

    def test_search_tool_never_indexed(self):
        index = retrieval.ToolIndex(TOOLS + [retrieval.SEARCH_SPEC], CONTRACT)
        self.assertNotIn(retrieval.SEARCH_TOOL, index.names)


class MerchantAnswerCacheTest(unittest.TestCase):
    def test_classifier(self):
        self.assertEqual(answer_cache.classify("What is my current balance?"), "volatile")
        self.assertEqual(answer_cache.classify("What did I spend yesterday?"), "relative")
        self.assertEqual(answer_cache.classify("Transfers on 2026-03-04?"), "anchored")
        self.assertEqual(answer_cache.classify("Which accounts do I have?"), "static")

    def test_relative_resolves_against_the_clock(self):
        today = answer_cache.window("spent today", 3 * 86400 + 5)
        self.assertEqual(today, ("rel", 3 * 86400, 4 * 86400))
        self.assertNotEqual(today, answer_cache.window("spent today", 4 * 86400 + 5))

    def test_hit_needs_similarity_and_judge(self):
        cache = answer_cache.AnswerCache(BagEmbedder(), FixedJudge(0.95))
        self.assertIsNone(cache.lookup("Which accounts do I have?", 0)[0])
        self.assertTrue(cache.insert("Which accounts do I have?", "A1 and A2", 0))
        answer, detail = cache.lookup("Which accounts do I have?", 50)
        self.assertEqual(answer, "A1 and A2")
        strict = answer_cache.AnswerCache(BagEmbedder(), FixedJudge(0.5))
        strict.insert("Which accounts do I have?", "A1 and A2", 0)
        self.assertIsNone(strict.lookup("Which accounts do I have?", 50)[0])

    def test_volatile_bypasses_and_is_never_stored(self):
        judge = FixedJudge(1.0)
        cache = answer_cache.AnswerCache(BagEmbedder(), judge)
        self.assertFalse(cache.insert("What is my balance right now?", "10", 0))
        self.assertIsNone(cache.lookup("What is my balance right now?", 0)[0])
        self.assertEqual(cache.stats["bypassed_volatile"], 1)
        self.assertEqual(judge.calls, 0)

    def test_window_must_match(self):
        cache = answer_cache.AnswerCache(BagEmbedder(), FixedJudge(1.0))
        cache.insert("How much did I spend yesterday?", "5", 86400 + 1)
        self.assertEqual(cache.lookup("How much did I spend yesterday?", 86400 + 9)[0], "5")
        self.assertIsNone(cache.lookup("How much did I spend yesterday?", 2 * 86400 + 9)[0])

    def test_capacity_evicts_least_used(self):
        cache = answer_cache.AnswerCache(BagEmbedder(), FixedJudge(1.0))
        for i in range(answer_cache.CAPACITY + 1):
            cache.insert(f"Which items are in volume {i}?", str(i), 0)
        self.assertEqual(len(cache.entries), answer_cache.CAPACITY)
        self.assertEqual(cache.stats["evictions"], 1)


class ArmDefinitionTest(unittest.TestCase):
    def test_arms_turn_on_only_their_own_mechanism(self):
        openai = resolve_arm("openai")
        self.assertEqual(set(openai["disabled_modules"]), {"M2", "M3", "M4"})
        fastmcp = resolve_arm("fastmcp")
        self.assertEqual(set(fastmcp["disabled_modules"]), {"M1", "M2", "M3", "M4"})
        self.assertEqual((fastmcp["server_cache_ttl"], fastmcp["server_list_cache_ttl"]),
                         (3600, 300))
        gateway = resolve_arm("gateway")
        self.assertEqual(set(gateway["disabled_modules"]), {"M1", "M2", "M3", "M4"})
        self.assertEqual(gateway["catalog_disclosure"], "gateway_search")
        merchant = resolve_arm("merchant")
        self.assertEqual(set(merchant["disabled_modules"]), {"M2", "M3", "M4"})
        self.assertTrue(merchant["answer_cache"])
        for arm in ("rw_openai", "rw_fastmcp", "rw_gateway", "rw_merchant"):
            self.assertEqual(METHOD_INFO[arm]["reproduction_status"], "core_mechanism")
            self.assertNotIn("复现", METHOD_INFO[arm]["scope"].replace("未复现", ""))


if __name__ == "__main__":
    unittest.main()
