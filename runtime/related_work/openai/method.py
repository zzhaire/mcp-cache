from exp_core.policies import make_policy

# OpenAI Agents SDK, MCP integration (checked 2026-12-12 against the docs and
# src/agents/mcp/server.py). Its only cache is ``cache_tools_list``: the client
# keeps the list_tools result and fetches it again only after
# ``invalidate_tools_cache()``, a reconnect or an expired session -- no TTL.
# That is the host's M1 store here (keyed by catalog version, so a list_changed
# refetches). The SDK caches no tool results, sign-ins or writes, and does not
# act on tool annotations (readOnlyHint etc. are passed through untouched), so
# M2–M4 are off. ``tool_filter`` needs a hand-written allow list per agent and
# is not a default behaviour, so it is not modelled.
POLICY = make_policy(
    "rw_openai", "Host 侧目录缓存",
    "OpenAI Agents SDK cache_tools_list：Host 缓存工具目录（M1），无 TTL、目录版本变化时重取；M2–M4 关。",
    ("M2", "M3", "M4"), ttl_seconds=0)
INFO = {
    "name": "openai", "method_id": "rw_openai",
    "reproduction_status": "core_mechanism",
    "source": "https://openai.github.io/openai-agents-python/mcp/",
    "scope": "实现 cache_tools_list；tool_filter 需人工白名单、不是默认行为，未建模；SDK 不依据 hint 改变行为",
}
