from exp_core.policies import make_policy

# Merchant et al., "Evaluating Temporal Semantic Caching and Workflow
# Optimization in Agentic Plan-Execute Pipelines" (arXiv:2605.20630v1),
# rewritten 2026-12-12 after reading the paper. The earlier arm turned on our
# M1–M4 stores; the paper has none of M2–M4. Its two layers:
# - a temporal semantic answer cache in front of the pipeline
#   (related_work/merchant/answer_cache.py), the paper's main contribution;
# - MCP workflow optimisations: a tool-discovery cache (the host's M1 store:
#   the catalog is fetched again only when its version changes; the paper's
#   24 h TTL never elapses within one task) and DAG-layered parallel execution
#   over a persistent server pool. Execution is serialised per server by the
#   paper's own per-server locks, and every task here has one server, so
#   parallel execution changes nothing and is not modelled; the persistent
#   connection is what every arm already has.
POLICY = {
    **make_policy(
        "rw_merchant", "Host 侧答案缓存",
        "时间感知的整题语义答案缓存（嵌入检索 top5、cos≥0.75、重排判定≥0.92、50 条 LCFU）＋工具发现缓存（M1）；M2–M4 关。",
        ("M2", "M3", "M4"), ttl_seconds=0),
    "answer_cache": True,
}
INFO = {
    "name": "merchant", "method_id": "rw_merchant",
    "reproduction_status": "core_mechanism",
    "source": "https://arxiv.org/abs/2605.20630v1",
    "scope": "实现时间分类＋语义答案缓存（§3.1–3.2、附录 A）与工具发现缓存（§3.3）；"
             "时间分类的正则原文未公开，为本文所写；按服务器加锁的并行执行在单服务器任务上等于串行，未建模",
}
