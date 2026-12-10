from exp_core.policies import make_policy

POLICY = make_policy(
    "rw_fastmcp", "Host 侧适配",
    "自写 Server 端 name+args 成功响应缓存，TTL 3600 s。",
    ("M1", "M2", "M3", "M4"), server_cache_ttl=3600, ttl_seconds=0)
INFO = {
    "name": "fastmcp", "method_id": "rw_fastmcp",
    "reproduction_status": "partial_adaptation",
    "source": "FastMCP ResponseCachingMiddleware",
    "scope": "服务端响应缓存适配；原生中间件与客户端 OAuth 待复现",
}
