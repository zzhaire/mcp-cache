"""Temporal semantic answer cache of Merchant et al. (arXiv:2605.20630v1).

The cache sits in front of the whole pipeline (§3.1). Each query is paired with
the run-time timestamp and classified (§3.2) into:

- Volatile: asks for live state -> bypasses the cache (never looked up, never stored);
- Static: no time dependence -> semantic retrieval;
- Relative ("yesterday", "last week"): resolved against the timestamp into a
  concrete window, then treated as Anchored;
- Anchored (a fixed window): semantic retrieval, and a hit needs a compatible window.

Retrieval: query embeddings (Qwen3-Embedding-0.6B), FAISS top_k=5, cosine
>= 0.75, then a reranker judge (Qwen3-Reranker-0.6B) accepting at >= 0.92;
capacity 50 entries with LCFU eviction (Appendix A). On a hit the cached answer
is returned and the pipeline does not run; on a miss the pipeline runs and its
answer is inserted.

The paper's classifier is "regex-based" without its rules; the rules below are
ours. "LCFU" is not expanded in the paper; it is implemented as least-frequently
used, ties to the least recently used. In this experiment a query is one user
turn and the cache lives for one task run (each case is a fresh world).
"""
import re

TOP_K = 5
TAU_SIM = 0.75
TAU_JUDGE = 0.92
CAPACITY = 50
DAY = 86400
JUDGE_INSTRUCTION = ("Judge whether the Document, an earlier user query, asks for exactly "
                     "the same information as the Query, so that the earlier answer can be "
                     "reused as the answer to the Query")
EMBED_INSTRUCTION = "Given a user query, retrieve earlier queries that ask for the same thing"

VOLATILE = re.compile(
    r"\b(right now|now|current(ly)?|latest|live|real[- ]?time|at the moment|at present|"
    r"as of now|up[- ]to[- ]date|still)\b", re.I)
# The paper defines volatile by *live state*, not by the presence of a
# time adverb. These are our lab-domain rules, not published regexes.
# Keep historical windows eligible and avoid catching definitional queries.
LIVE_STATE = re.compile(
    r"\b(balances?|funds available|amount due|overdue|transactions?|"
    r"stock|inventory|availability|in stock|how many .{0,40} left|"
    r"prices?|quotes?|fares?|exchange rates?|conversion rates?|"
    r"status|usage|data used|has used|billing cycle|play counts?|"
    r"has been played|volume level|remaining|pending|unread)\b", re.I)
DEFINITION = re.compile(
    r"^\s*(?:define\b|what (?:does .+ mean|is (?:a|an)\b)|"
    r"(?:explain|describe) (?:the (?:term|concept)|how)\b)", re.I)
RELATIVE = re.compile(
    r"\b(today|yesterday|tomorrow|this (week|month|year)|last (week|month|year|\d+ days?)|"
    r"past (week|month|year|\d+ days?)|(\d+|a|one|two|three) (days?|weeks?|months?) ago|"
    r"recent(ly)?)\b", re.I)
MONTHS = ("january|february|march|april|may|june|july|august|september|october|"
          "november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec")
ANCHORED = re.compile(
    r"\b(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4}|(" + MONTHS + r")\.? \d{1,2}(st|nd|rd|th)?"
    r"(,? \d{4})?|\d{1,2}(st|nd|rd|th)? (of )?(" + MONTHS + r")(,? \d{4})?|(in|during) \d{4})\b",
    re.I)

UNITS = {"day": 1, "days": 1, "week": 7, "weeks": 7, "month": 30, "months": 30,
         "year": 365, "years": 365}
COUNTS = {"a": 1, "one": 1, "two": 2, "three": 3}


_CLOCK_HEADER = re.compile(
    r"^\s*Today is \w+, \w+ \d{1,2}, \d{4}, \d{1,2}:\d{2}\.\s+", re.I)


def temporal_text(text):
    # A leading clock supplied by the environment is not a requested time
    # interval. Only ignore it for temporal parsing, never edit the prompt.
    return _CLOCK_HEADER.sub("", text or "", count=1)


def classify(text):
    text = temporal_text(text)
    if VOLATILE.search(text):
        return "volatile"
    if RELATIVE.search(text or ""):
        return "relative"
    if ANCHORED.search(text or ""):
        return "anchored"
    if LIVE_STATE.search(text or "") and not DEFINITION.search(text or ""):
        return "volatile"
    return "static"


def window(text, now):
    """The concrete time window a query refers to, or None for a static query.

    Relative phrases resolve against ``now`` (virtual seconds) to day-aligned
    windows; anchored dates are kept as their normalised literal.
    """
    text = temporal_text(text).lower()
    match = RELATIVE.search(text)
    if match:
        today = int(now // DAY) * DAY
        phrase = match.group(0)
        if phrase == "today" or phrase.startswith("recent"):
            return ("rel", today, today + DAY)
        if phrase == "yesterday":
            return ("rel", today - DAY, today)
        if phrase == "tomorrow":
            return ("rel", today + DAY, today + 2 * DAY)
        parts = phrase.split()
        if parts[0] == "this":
            span = UNITS[parts[1]] * DAY
            return ("rel", today - span + DAY, today + DAY)
        if parts[-1] == "ago":
            n = COUNTS.get(parts[0]) or int(parts[0])
            start = today - n * UNITS[parts[1]] * DAY
            return ("rel", start, start + DAY)
        n = int(parts[1]) if parts[1].isdigit() else 1
        unit = parts[-1]
        return ("rel", today - n * UNITS[unit] * DAY, today)
    match = ANCHORED.search(text)
    if match:
        return ("abs", " ".join(match.group(0).split()))
    return None


class AnswerCache:
    def __init__(self, embedder=None, reranker=None):
        self.embedder, self.reranker = embedder, reranker
        self.entries = []  # dicts: query, answer, vector, window, uses, last
        self.clock = 0
        self.stats = {"lookups": 0, "bypassed_volatile": 0, "hits": 0, "misses": 0,
                      "inserts": 0, "evictions": 0, "candidates_judged": 0}

    def lookup(self, query, now):
        """The cached answer for ``query``, or None. Returns (answer, detail)."""
        self.clock += 1
        kind = classify(query)
        if kind == "volatile":
            self.stats["bypassed_volatile"] += 1
            return None, {"class": kind}
        self.stats["lookups"] += 1
        if not self.entries:
            self.stats["misses"] += 1
            return None, {"class": kind}
        import faiss
        import numpy as np
        vector = self.embedder.encode([query], instruction=EMBED_INSTRUCTION)
        matrix = np.stack([entry["vector"] for entry in self.entries])
        index = faiss.IndexFlatIP(matrix.shape[1])
        index.add(matrix)
        similarities, ids = index.search(vector, min(TOP_K, len(self.entries)))
        wanted = window(query, now)
        candidates = [(float(sim), self.entries[i]) for sim, i in zip(similarities[0], ids[0])
                      if i >= 0 and sim >= TAU_SIM and self.entries[i]["window"] == wanted]
        detail = {"class": kind, "window": wanted,
                  "nearest": float(similarities[0][0]) if len(ids[0]) else None}
        if not candidates:
            self.stats["misses"] += 1
            return None, detail
        self.stats["candidates_judged"] += len(candidates)
        scores = self.reranker.scores(JUDGE_INSTRUCTION, query,
                                      [entry["query"] for _, entry in candidates])
        best = max(range(len(candidates)), key=lambda i: scores[i])
        detail["judge"] = scores[best]
        if scores[best] < TAU_JUDGE:
            self.stats["misses"] += 1
            return None, detail
        entry = candidates[best][1]
        entry["uses"] += 1
        entry["last"] = self.clock
        self.stats["hits"] += 1
        detail["matched"] = entry["query"]
        return entry["answer"], detail

    def insert(self, query, answer, now):
        if classify(query) == "volatile" or not answer:
            return False
        self.clock += 1
        vector = self.embedder.encode([query], instruction=EMBED_INSTRUCTION)[0]
        if len(self.entries) >= CAPACITY:
            victim = min(range(len(self.entries)),
                         key=lambda i: (self.entries[i]["uses"], self.entries[i]["last"]))
            del self.entries[victim]
            self.stats["evictions"] += 1
        self.entries.append({"query": query, "answer": answer, "vector": vector,
                             "window": window(query, now), "uses": 0, "last": self.clock})
        self.stats["inserts"] += 1
        return True
