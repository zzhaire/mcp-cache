"""Repeat the conservative comparison with provenance captured at the physical read."""

from pathlib import Path
from unittest.mock import patch
import sys
import lab_host, pressure19, preserve, server_stress
from proven import Verified
from contextlib import contextmanager


@contextmanager
def verified_host():
    """Wrap one local runner.run_task call under client-receipts in a dedicated process."""
    with patch.object(lab_host, "Outstanding", Verified), lab_host.host() as counters:
        yield counters


def main(part, dest):
    dest.mkdir(exist_ok=True, parents=True)
    with (
        patch.object(lab_host, "Outstanding", Verified),
        patch.object(pressure19, "Outstanding", Verified),
    ):
        if part == "risk":
            pressure19.risk(dest)
        elif part.isdigit():
            server_stress.run(dest, int(part))
        elif part == "edges":
            preserve.spot(dest, "preserve")
        else:
            preserve.compare(part, dest)


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]))
