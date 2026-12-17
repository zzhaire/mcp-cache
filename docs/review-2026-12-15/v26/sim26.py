from unittest.mock import patch
from pathlib import Path
import sys, stress25, rotate25
from plan26 import Work, Model
from challenge26 import local

if __name__ == "__main__":
    out = Path(sys.argv[1])
    n = int(sys.argv[2])
    if sys.argv[3] == "trial":
        local(out, n, ["vertical", "anchor", "guard", "closed", "settle"])
    else:
        mod = {"fixed": stress25, "rotate": rotate25}[sys.argv[3]]
        with patch.object(mod, "Router", Work), patch.object(mod, "Session", Model):
            mod.small(out, n, ["settle"])
