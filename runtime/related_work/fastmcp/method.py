from exp_core.policies import make_policy

# FastMCP ResponseCachingMiddleware, v4.2.9 defaults (checked 2026-12-12 against
# fastmcp_slim/fastmcp/server/middleware/caching.py): tools/call cached 3600 s,
# tools/list cached 300 s, both partitioned by the caller's access token, every
# tool cached (writes too -- no annotation is read), only successful results,
# no invalidation but expiry. It sits in the server, so a hit still costs the
# client its request: the arm can save backend work, never MCP requests, model
# tokens or model calls. The host side is the bare host (M1–M4 off).
POLICY = {
    **make_policy(
        "rw_fastmcp", "Server 侧中间件",
        "Server 端 ResponseCachingMiddleware：tools/call 按鉴权分区+name+args 缓存成功响应 3600 s，"
        "tools/list 按鉴权分区缓存 300 s；写工具同样缓存，只靠 TTL 失效。",
        ("M1", "M2", "M3", "M4"), server_cache_ttl=3600, ttl_seconds=0),
    "server_list_cache_ttl": 300,
}
INFO = {
    "name": "fastmcp", "method_id": "rw_fastmcp",
    "reproduction_status": "core_mechanism",
    "source": "FastMCP ResponseCachingMiddleware (PrefectHQ/fastmcp v4.2.9)",
    "scope": "实现 tools/call 与 tools/list 的默认缓存；resources/prompts 在本实验无对应操作；"
             "续答轮、InputRequired、task 结果三种排除条件在本实验不出现",
}
