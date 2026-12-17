"""Diagnostic prompt for batching only independent current reads."""

import sys
from pathlib import Path
from unittest.mock import patch

import claude_check
from ours import client_reuse

HINT = (
    "Earlier turns are historical. For current or repeated observations, use successful "
    "reads from this user turn, including fresh results from the latest runtime block. "
    "Fetch missing independent reads together once. Read again after relevant changes "
    "or for each requested additional observation. Respect requested ordering and "
    "label the observations in chronological order. Never repeat a write to refresh data. "
)

if __name__ == "__main__":
    with patch.object(client_reuse, "LIVE_HINT", HINT):
        claude_check.run(Path(sys.argv[1]), "precise", int(sys.argv[2]))
