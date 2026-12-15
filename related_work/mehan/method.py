from exp_core.policies import make_policy

POLICY = make_policy(
    "rw_mehan", "Host 侧适配", "仅复用相同条件下的失败操作状态。",
    ("M1", "M2", "M3"), m4_failure_only=True)
INFO = {
    "name": "mehan", "method_id": "rw_mehan",
    "reproduction_status": "diagnostic_control",
    "source": "https://arxiv.org/abs/2609.00072v1",
    "scope": "本文构造的失败状态控制；原工作（单作者审计研究）没有提出可运行的复用机制，"
             "12-12 核对原文后不再作为相关工作基线臂，只在相关工作中引用",
}
