"""Several tasks of one user through one host, one after another.

A lab task may say which task each of its turns belongs to (``"tasks"``: one
number per turn). Every task starts a new conversation. What the host keeps
from the tasks before is the arm's business (``session.across_tasks``):

- ``none``    nothing: the catalog, the sign-ins and every read are dropped,
              as if each task ran on its own (the rule the design sets);
- ``access``  the catalog and the sign-ins stay; read results do not;
- ``static``  also reads of the ``static`` class (they change with the
              catalog only);
- ``all``     every read stays, under the validity rules that apply within a
              task: a write, a lapsed sign-in or an expiry still ends it;
- ``revalidate``  as ``static``, and the host remembers which other reads were
              made: it treats them as expired when a task starts (the host
              cannot know how long ago the last task was) and fetches again,
              before the model decides, those the new task asks about
              (``prefetch``). What reaches the model was read in this task.
"""
LEVELS = ("none", "access", "static", "all", "revalidate")


class TaskScopes:
    def __init__(self, base, tasks, level, contract, runtime, access):
        if level not in LEVELS:
            raise ValueError(f"session.across_tasks: {level!r}")
        self.base, self.tasks, self.level = base, tasks, level
        self.contract, self.runtime, self.access = contract or {}, runtime, access
        self.current = tasks[0] if tasks else None
        if tasks:
            access.scope_for = self.scope_for

    @property
    def task_scope(self):
        return self.base if self.current is None else f"{self.base}#task{self.current}"

    def scope_for(self, name):
        """The scope a call's result is kept under."""
        if self.level in ("all", "revalidate"):
            return self.base
        if self.level == "static" and (self.contract.get(name) or {}).get(
                "fresh_class") == "static":
            return self.base
        return self.task_scope

    def scopes(self):
        """The scopes whose reads the current task may be handed."""
        return {self.base, self.task_scope}

    def enter(self, turn_index):
        """Call when a turn begins; returns whether a new task started."""
        if not self.tasks or self.tasks[turn_index] == self.current:
            return False
        self.current = self.tasks[turn_index]
        if self.level == "none":
            # As a host that starts every task from nothing.
            self.access.tokens.clear()
            if getattr(self.runtime, "supports_meta", False):
                self.runtime.forget_everything()
        elif self.level == "revalidate" and getattr(self.runtime, "supports_meta", False):
            self.runtime.expire_reads(keep=("static",))
        return True
