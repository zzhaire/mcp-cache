"""How many steps one user turn may take: a flat count, or the task's own.

A flat per-turn cap is the wrong unit. The cap has to hold the longest turn's
reference solution, and an agent needs more steps than the reference does: it
signs in again when a call comes back unauthorized and retries it, and it
spends a step on the answer. Where the cap is shorter than that, the agent runs
out inside the first turn -- the turn whose stores are still empty, so there is
nothing to save there yet -- and both arms lose the end of the task. The paired
comparison then measures the cap instead of the method.

``reference`` asks for the per-task budget below. An integer keeps a flat cap,
so a configuration that names one still reproduces byte for byte.
"""
import argparse

REFERENCE = "reference"
FLOOR = 16
# Keep in step with data/select_sets.TURN_CAP: a case is only selected if its
# reference solution stays within it in every turn (tests/test_step_budget.py
# checks the two have not drifted apart).
SELECTED_TURN_CAP = 16
CEILING = 3 * SELECTED_TURN_CAP + 4
_TASKS = {}


def turn_step_budget(task, floor=FLOOR, ceiling=None):
    """Allow each reference step a sign-in and a retry, plus the final answer.

    Unbounded by default, which is what the model-free replays want: they cost
    nothing, so there is no reason to cut a long task short there. A ceiling is
    for runs that spend a model quota (see ``task_budget``).
    """
    gold = task.get("gold") if isinstance(task, dict) else None
    if not gold:
        return floor
    needed = max(3 * len(turn["steps"]) + 4 for turn in gold)
    return max(floor, needed if ceiling is None else min(needed, ceiling))


def task_budget(dataset, task_id, floor=FLOOR, ceiling=CEILING):
    """What one task's run may spend. Only the lab server carries reference
    solutions, so a run against a benchmark's own environment keeps the floor.

    Bounded by ``CEILING``: a selected case never reaches it, and a task longer
    than selection admits runs out of steps instead of spending a quota on its
    own. Such a run is reported as truncated and left out of the pairs.
    """
    if dataset != "lab":
        return floor
    if not _TASKS:
        # Lazy: the task table pulls in the lab world, which the planner and the
        # runner do not otherwise need.
        from exp_core.lab.harness import load_tasks
        _TASKS.update(load_tasks())
    task = _TASKS.get(task_id)
    return turn_step_budget(task, floor, ceiling) if task else floor


def setting(value):
    """Config and argparse type: ``reference``, or a positive step count."""
    if isinstance(value, str) and value.strip().lower() == REFERENCE:
        return REFERENCE
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("max steps must be at least 1")
    return number


def resolve(configured, dataset=None, task_id=None, floor=FLOOR):
    """The step count a run may take, from what the configuration asked for.

    Both arms of a case resolve to the same number: the budget reads the task,
    never the method.
    """
    if isinstance(configured, str):
        if setting(configured) != REFERENCE:
            return setting(configured)
        return task_budget(dataset, task_id, floor)
    return configured
