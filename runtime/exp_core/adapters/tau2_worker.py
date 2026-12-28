"""Official tau2 telecom solo environment scored like tau2's default ALL evaluation.

tau2 multiplies only the components named in a task's reward_basis. Scoring
with EnvironmentEvaluator alone silently dropped ACTION, so tasks whose answer
is "transfer to a human" passed without the agent doing anything.
"""
import json
from pathlib import Path
import sys
import uuid
from contextlib import redirect_stdout

# Third-party imports can log during registry initialization.
with redirect_stdout(sys.stderr):
    from tau2.agent.llm_agent import LLMSoloAgent
    from tau2.data_model.message import AssistantMessage, ToolCall
    from tau2.data_model.tasks import Task
    from tau2.domains.telecom.environment import get_environment
    from tau2.data_model.tasks import RewardType
    from tau2.environment.toolkit import get_tool_types
    from tau2.evaluator.evaluator_action import ActionEvaluator
    from tau2.evaluator.evaluator_communicate import CommunicateEvaluator
    from tau2.evaluator.evaluator_env import EnvironmentEvaluator

from exp_core.settings import DATA

ENV_BASES = {RewardType.DB, RewardType.ENV_ASSERTION}


def tool_types(environment):
    types = get_tool_types(environment.tools) if environment.tools is not None else {}
    if environment.user_tools is not None:
        types.update(get_tool_types(environment.user_tools))
    return types


def score(task, history):
    """Mirror tau2 evaluate_simulation(EvaluationType.ALL) for a stopped solo run."""
    if task.evaluation_criteria is None:
        return {"reward": 1.0, "reward_basis": None, "info": {"note": "No evaluation criteria"},
                "success": True}
    basis = set(task.evaluation_criteria.reward_basis)
    # NL assertions need an LLM judge; none of the frozen telecom tasks use them.
    unsupported = basis - ENV_BASES - {RewardType.ACTION, RewardType.COMMUNICATE}
    if unsupported:
        raise ValueError(f"Unsupported tau2 reward_basis {sorted(unsupported)}")
    env_info = EnvironmentEvaluator.calculate_reward(
        get_environment, task, history, solo_mode=True, strict_replay=True)
    action_info = ActionEvaluator.calculate_reward(
        task=task, full_trajectory=history,
        tool_types=tool_types(get_environment(solo_mode=True)))
    communicate_info = CommunicateEvaluator.calculate_reward(task=task, full_trajectory=history)
    reward, breakdown = 1.0, {}
    for bases, info in ((ENV_BASES, env_info), ({RewardType.ACTION}, action_info),
                        ({RewardType.COMMUNICATE}, communicate_info)):
        if basis & bases:
            breakdown.update(info.reward_breakdown or {})
            reward *= info.reward
    value = env_info.model_dump(mode="json")
    value.update(
        reward=reward,
        reward_basis=sorted(b.value for b in basis),
        reward_breakdown={k.value if hasattr(k, "value") else k: v for k, v in breakdown.items()},
        action_checks=action_info.model_dump(mode="json").get("action_checks"),
        communicate_checks=communicate_info.model_dump(mode="json").get("communicate_checks"),
        env_reward=env_info.reward,
        scorer="tau2 ALL (reward_basis product)")
    value["success"] = reward == 1
    return value


def main():
    for line in sys.stdin:
        try:
            command = json.loads(line)
            with redirect_stdout(sys.stderr):
                if command["action"] == "init":
                    raw = next(x for x in json.loads((DATA / "tau2-tasks.json").read_text())
                               if x["id"] == command["id"])
                    task = Task.model_validate(raw)
                    environment = get_environment(solo_mode=True)
                    initial = task.initial_state
                    history = list(initial.message_history or []) if initial else []
                    environment.set_state(
                        initialization_data=initial.initialization_data if initial else None,
                        initialization_actions=initial.initialization_actions if initial else None,
                        message_history=history)
                    tools = environment.get_tools() + environment.get_user_tools()
                    agent = LLMSoloAgent(tools=list(tools), domain_policy=environment.get_policy(),
                                         task=task, llm="not-used-for-inference")
                    value = {
                        "instruction": agent.system_prompt,
                        "tools": [tool.openai_schema["function"] for tool in tools],
                        "readonly": {tool.name: not environment._is_mutating_tool(tool.name)
                                     for tool in tools},
                        "mode": "official telecom solo; JSON done substitutes the stop tool",
                        "executor": "tau2-bench v1.0.1",
                    }
                elif command["action"] == "call":
                    tool_call = ToolCall(id=str(uuid.uuid4()), name=command["name"],
                                         arguments=command["arguments"], requestor="assistant")
                    response = environment.get_response(tool_call)
                    history.extend([AssistantMessage(role="assistant", tool_calls=[tool_call]), response])
                    if response.error:
                        raise ValueError(response.content)
                    try:
                        value = json.loads(response.content)
                    except (TypeError, json.JSONDecodeError):
                        value = response.content
                elif command["action"] == "oracle":
                    value = score(task, history)
                elif command["action"] == "close":
                    value = {}
                else:
                    raise ValueError("Unknown command")
            print(json.dumps({"ok": True, "value": value}, default=str), flush=True)
        except Exception as error:
            print(json.dumps({"ok": False, "error": str(error)}), flush=True)


if __name__ == "__main__":
    main()
