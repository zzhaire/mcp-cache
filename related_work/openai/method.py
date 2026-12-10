from exp_core.policies import make_policy

POLICY = make_policy(
    "rw_openai", "Host 侧适配", "局部 M1 适配；尚未复现官方 SDK 目录路径、Hint 与过滤。",
    ("M2", "M3", "M4"), ttl_seconds=0)
INFO = {
    "name": "openai", "method_id": "rw_openai",
    "reproduction_status": "partial_adaptation",
    "source": "https://openai.github.io/openai-agents-python/mcp/",
    "scope": "自写目录／API 文档缓存；官方 SDK、Hint 和 tool_filter 待复现",
}
