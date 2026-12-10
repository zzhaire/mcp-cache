from exp_core.policies import make_policy

POLICY = make_policy(
    "rw_gateway", "Host 侧适配", "Host 侧 M1＋M2＋M3 固定组合。", ("M4",))
INFO = {
    "name": "gateway", "method_id": "rw_gateway",
    "reproduction_status": "partial_adaptation",
    "source": "https://arxiv.org/abs/2607.15593v2",
    "scope": "未复现工具推荐、查询改写与会话路由",
}
