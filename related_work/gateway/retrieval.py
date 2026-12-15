"""Tool recommendation of the MCP Gateway (Li et al., arXiv:2607.15593v2, ATC 2026).

What this implements on the shared host, with the paper's section:

- Tool Search is an ordinary MCP tool the server always lists; the host (or the
  agent) sends it a query and gets back a subset of the catalog in List Tools
  form (§4.3, "Interface for tool recommendation").
- Hybrid retrieval (§4.3, Eq. 1): a dense index (pretrained encoder, cosine)
  and a sparse BM25 index (k1=1.2, b=0.75), both built from the tool name,
  description and top-level parameter names; the sparse side also splits
  camelCase/snake_case and drops stop words. Each side returns L=120
  candidates; Reciprocal Rank Fusion with RRF_k=20 ranks the union; Top-K=15
  is returned (§6.2 settles on 15).
- Knowledge Cache (§7 Lesson 3): prerequisite chains are computed once from the
  tool schemas, and each retrieved tool's chain is added to the result, so the
  agent gets an executable chain without another search.
- LRU cache of <intent, tool set> (§7 Lesson 3), 64 entries, to skip retrieval
  for a repeated intent. The paper does not give its similarity rule, so only an
  identical (normalised) intent hits; it changes latency, not what is returned.

Not implemented: the LLM query rewriter and rule extractor (§7 Lesson 4, an
optional per-tenant feature), protocol conversion, auth offload and session
routing (§4.1, §4.2, §4.4), which have no counterpart on a single local server.

The paper does not say how prerequisites are derived from schemas. Here a tool
that needs a sign-in depends on the sign-in tool, and a tool's required
parameter ``x_id`` (or ``x``) depends on one read tool of the same app that
does not take that parameter and whose name or description mentions ``x``
(the one with the fewest parameters) -- the read that produces the value.
"""
from collections import OrderedDict
import json
import re

TOP_K = 15
CANDIDATES = 120
RRF_K = 20
BM25_K1, BM25_B = 1.2, 0.75
LRU_SIZE = 64
SEARCH_TOOL = "tool_search"
QUERY_INSTRUCTION = "Given a user request, retrieve the tools needed to fulfil it"

SEARCH_SPEC = {
    "name": SEARCH_TOOL,
    "description": "Search the tool catalog. Takes a natural-language query describing "
                   "what you need to do and returns the most relevant tools with their "
                   "full descriptions and parameters, which you may then call.",
    "parameters": {"type": "object",
                   "properties": {"query": {"type": "string"}},
                   "required": ["query"]},
}

STOP = frozenset("""a an the and or of to for in on at by with from is are was were be been
this that these those it its as into over under if then than so not no can could would
should will may might must do does did done have has had get gets set sets use used
one all any each every some more most other such only own same your you i we they""".split())


def split_identifier(text):
    """camelCase and snake_case pieces, lower-cased."""
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    return [piece.lower() for piece in re.split(r"[^A-Za-z0-9]+", text) if piece]


def sparse_tokens(text):
    return [token for token in split_identifier(text) if token not in STOP]


def tool_text(tool):
    """Name, description and top-level parameter names (§4.3)."""
    parameters = tool.get("parameters") or {}
    names = list((parameters.get("properties") or parameters).keys()
                 if isinstance(parameters, dict) else [])
    return " ".join([tool["name"], tool.get("description") or "", *names])


def required_parameters(tool):
    parameters = tool.get("parameters") or {}
    if "properties" in parameters:
        return list(parameters.get("required") or parameters["properties"])
    return list(parameters)


def rrf(rankings, k=RRF_K):
    """Reciprocal Rank Fusion (Eq. 1): a tool scores sum 1/(k + rank), rank from 1."""
    scores = {}
    for ranking in rankings:
        for rank, name in enumerate(ranking, start=1):
            scores[name] = scores.get(name, 0.0) + 1.0 / (k + rank)
    return [name for name, _ in sorted(scores.items(), key=lambda item: (-item[1], item[0]))]


def prerequisite_map(tools, contract=None, login_tool="auth_login"):
    """Knowledge Cache: tool -> the tools it directly needs first.

    ``contract`` (name -> {"app", "kind", "principal", ...}) is the server's own
    description of its tools, the part of an OpenAPI spec the gateway reads.
    """
    contract = contract or {}
    by_name = {tool["name"]: tool for tool in tools}
    words = {name: set(split_identifier(tool_text(tool))) for name, tool in by_name.items()}
    needs = {}
    for name, tool in by_name.items():
        spec = contract.get(name, {})
        direct = []
        if spec.get("principal") and login_tool in by_name and name != login_tool:
            direct.append(login_tool)
        for parameter in required_parameters(tool):
            pieces = [p for p in split_identifier(parameter) if p not in {"id", "ids", "name"}]
            if not pieces:
                continue
            head = pieces[0]
            producers = [
                other for other, other_tool in by_name.items()
                if other != name
                and contract.get(other, {}).get("kind") == "read"
                and contract.get(other, {}).get("app") == spec.get("app")
                and parameter not in required_parameters(other_tool)
                and (head in words[other] or head + "s" in words[other])]
            if producers:
                producers.sort(key=lambda other: (len(required_parameters(by_name[other])), other))
                direct.append(producers[0])
        needs[name] = list(dict.fromkeys(direct))
    return needs


def chain(name, needs):
    """``name``'s prerequisites, deepest first (a topological order)."""
    order, seen = [], set()

    def visit(node, path):
        for before in needs.get(node, ()):
            if before in path or before in seen:
                continue
            visit(before, path | {before})
            seen.add(before)
            order.append(before)

    visit(name, {name})
    return order


class ToolIndex:
    """The gateway's hybrid retrieval engine over one catalog version."""

    def __init__(self, tools, contract=None, embedder=None, top_k=TOP_K):
        from rank_bm25 import BM25Okapi
        self.tools = [tool for tool in tools if tool["name"] != SEARCH_TOOL]
        self.names = [tool["name"] for tool in self.tools]
        self.top_k = top_k
        self.bm25 = BM25Okapi([sparse_tokens(tool_text(tool)) for tool in self.tools],
                              k1=BM25_K1, b=BM25_B)
        self.embedder = embedder
        self.vectors = (embedder.encode([tool_text(tool) for tool in self.tools])
                        if embedder is not None and self.tools else None)
        self.needs = prerequisite_map(self.tools, contract)
        self.lru = OrderedDict()
        self.stats = {"searches": 0, "lru_hits": 0, "prerequisites_added": 0}

    def dense_ranking(self, query):
        if self.vectors is None:
            return []
        import faiss
        index = faiss.IndexFlatIP(self.vectors.shape[1])
        index.add(self.vectors)
        query_vector = self.embedder.encode([query], instruction=QUERY_INSTRUCTION)
        _, ids = index.search(query_vector, min(CANDIDATES, len(self.names)))
        return [self.names[i] for i in ids[0] if i >= 0]

    def sparse_ranking(self, query):
        tokens = sparse_tokens(query)
        if not tokens:
            return []
        scores = self.bm25.get_scores(tokens)
        ranked = sorted(range(len(self.names)), key=lambda i: (-scores[i], self.names[i]))
        return [self.names[i] for i in ranked[:CANDIDATES] if scores[i] > 0]

    def search(self, query, k=None):
        """Top-k tool names, then their prerequisite chains (Knowledge Cache)."""
        k = k or self.top_k
        self.stats["searches"] += 1
        intent = " ".join((query or "").lower().split())
        if intent in self.lru:
            self.lru.move_to_end(intent)
            self.stats["lru_hits"] += 1
            return list(self.lru[intent])
        top = rrf([self.dense_ranking(query), self.sparse_ranking(query)])[:k]
        result = list(top)
        for name in top:
            for before in chain(name, self.needs):
                if before not in result:
                    result.append(before)
                    self.stats["prerequisites_added"] += 1
        self.lru[intent] = list(result)
        if len(self.lru) > LRU_SIZE:
            self.lru.popitem(last=False)
        return result

    def entries(self, names):
        by_name = {tool["name"]: tool for tool in self.tools}
        return [by_name[name] for name in names if name in by_name]


def describe(index):
    return json.dumps(index.stats)
