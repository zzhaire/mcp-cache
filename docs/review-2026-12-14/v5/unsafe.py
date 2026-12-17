"""Negative control only. Restore data caching for slow reads within one step."""

from pathlib import Path
import sys
from unittest.mock import patch
from study import check, config
from exp_core.scheduler import Scheduler


def policy(_):
    cfg = config("demand")
    cfg["scheduler"]["overrides"]["ttl"]["slow"] = 1
    return cfg


normalize = Scheduler._normalize


def same_step(self, name, meta):
    info = normalize(self, name, meta)
    if (meta or {}).get("fresh_class") == "slow":
        info["fresh_class"] = "slow"
    return info


if __name__ == "__main__":
    with (
        patch.object(check, "client_policy", policy),
        patch.object(Scheduler, "_normalize", same_step),
    ):
        check.run(sys.argv[1], "one_step", Path(sys.argv[2]))
