from exp_core.policies import make_policy

POLICY = make_policy(
    "rw_merchant", "Host 侧适配", "固定 M1–M4 组合，无决策前状态提供。", ())
INFO = {
    "name": "merchant", "method_id": "rw_merchant",
    "reproduction_status": "partial_adaptation",
    "source": "Merchant et al., MCP workflow optimization",
    "scope": "未复现语义答案缓存与跨服务器并行；旧 fixed 的诊断语义",
}
