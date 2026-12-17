"""Post-run falsification. No world, trace, or audit signal is sent to the policy."""

import witness19, sys, final19
from pathlib import Path

# Include all catalogue observations, even version announcements returned with note.
prev = witness19.apply


def observed(w, n, a):
    if n == "lab_note":
        return w.note(**a)["catalog_version"]
    return prev(w, n, a)


if __name__ == "__main__":
    witness19.apply = observed
    witness19.attempt = final19.main
    witness19.gather(sys.argv[1], Path(sys.argv[2]))
