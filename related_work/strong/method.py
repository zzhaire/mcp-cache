from exp_core.policies import make_policy

# Same abilities as the paper's method (tool contract, operation keys, status
# query, signing in again on its own), but conventional fixed rules: a TTL per
# class in seconds, no caching of volatile reads, a write drops every cached
# read of its app, and nothing extra is shown to the model. The difference
# between this arm and "ours" is the scheduling policy, not the capabilities.
POLICY = make_policy(
    "strong", "能力对等基线",
    "与本文方法相同的契约与恢复能力，固定的常规规则（TTL、按应用失效、不提供额外状态）。",
    ())
POLICY["scheduler"] = "fixed_rules"
INFO = {
    "name": "strong", "method_id": "strong",
    "reproduction_status": "reference",
    "source": "configs/scheduler-presets.json: fixed_rules",
    "scope": "能力对等的强基线；不是任何已有工作的复现",
}
