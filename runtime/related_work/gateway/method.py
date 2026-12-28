from exp_core.policies import make_policy

# MCP Gateway (Li et al., arXiv:2607.15593v2, SIGOPS ATC 2026), rewritten
# 2026-12-12 after reading the paper. The earlier arm turned on our own
# M1+M2+M3 stores, none of which the paper has (it caches no tool results and
# no sign-in tokens). Its core is tool recommendation: a Tool Search tool backed
# by hybrid dense+BM25 retrieval with RRF, Top-15, plus prerequisite chains from
# a Knowledge Cache -- see related_work/gateway/retrieval.py. The host stores
# stay off (the paper adds no host cache); a search is a request to the server.
POLICY = make_policy(
    "rw_gateway", "Gateway 侧工具推荐",
    "Tool Search：稠密＋BM25 混合检索、RRF 融合、Top-15 ＋ 前置工具链；Host 侧 M1–M4 全关。",
    ("M1", "M2", "M3", "M4"), ttl_seconds=0, catalog_disclosure="gateway_search")
INFO = {
    "name": "gateway", "method_id": "rw_gateway",
    "reproduction_status": "core_mechanism",
    "source": "https://arxiv.org/abs/2607.15593v2",
    "scope": "实现 Tool Search 混合检索（§4.3）、Knowledge Cache 与 LRU（§7 Lesson 3）；"
             "未实现可选的 LLM 查询改写（§7 Lesson 4）及协议转换、鉴权卸载、会话路由（单机无对应）；"
             "稠密编码器原文未指定，用 Qwen3-Embedding-0.6B；前置链的依赖分析规则原文未给，见 retrieval.py",
}
