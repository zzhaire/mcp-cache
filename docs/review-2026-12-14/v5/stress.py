import sys
from pathlib import Path
from unittest.mock import patch
import csv
import os
from study import check, config, HERE
import pressure
import limited
from summarize import write

OUTPUT = Path(os.getenv("REPLAY_OUTPUT", HERE))

if __name__ == "__main__":
    root = Path(sys.argv[1])
    arg = sys.argv[2]
    if arg == "stress":
        with patch.object(pressure, "client_policy", config):
            rows = [pressure.stress("receipts", i) for i in range(100, 200)]
        write(OUTPUT / "pressure.csv", rows)
        print({k: sum(r[k] for r in rows) for k in rows[0] if k not in ("arm", "seed")})
    elif arg == "export":
        rows = []
        for start in range(94400, 94432, 8):
            with (root / str(start) / "mixed-no_pin.csv").open() as f:
                rows.extend(csv.DictReader(f))
        assert len(rows) == len(set(r["case"] for r in rows)) == 32
        write(OUTPUT / "limited.csv", rows)
    else:

        def empty(_):
            policy = config("receipts")
            policy["scheduler"]["overrides"]["ttl"]["client_only"]["public_static"] = []
            return policy

        with patch.object(check, "client_policy", empty):
            limited.run(root, int(arg))
