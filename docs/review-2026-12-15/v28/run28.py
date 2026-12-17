from pathlib import Path
from contextlib import nullcontext
import sys, run27
from meter28 import witness


def launch(mode, part, out):
    ctx = nullcontext()
    if mode == "flight":
        from flight28 import dispatch

        ctx = dispatch()
    elif mode != "base":
        from engine28 import execution

        ctx = execution(mode)
    with witness(out, mode, part), ctx as owner:
        if part == "overlap":
            import overlap28

            overlap28.run(out)
        else:
            run27.run("verified", part, out)
    if mode == "flight":
        (out / f"flight-{part}-joins.txt").write_text(str(owner.joins))
    (out / f"verified-{part}.csv").rename(out / f"{mode}-{part}.csv")


if __name__ == "__main__":
    launch(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
