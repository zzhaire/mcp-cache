"""Independent capability probe, outside any scored run."""

from pathlib import Path
from tempfile import TemporaryDirectory
import sys, subprocess
from exp_core.runner import MCP, free_port, wait_server
from trial16 import write


def test():
    rows = []
    port = free_port()
    with (
        TemporaryDirectory() as tmp,
        subprocess.Popen(
            [sys.executable, "-m", "exp_core.adapters.server", "--port", str(port)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ) as proc,
    ):
        try:
            wait_server(proc, port)
            m = MCP(port, Path(tmp) / "trace")
            m.initialize()
            for count in [1, 2, 1]:
                requests = [
                    dict(jsonrpc="2.0", method="tools/list", id=i + 2, params={})
                    for i in range(count)
                ]
                r = m.session.post(
                    m.url, json=requests[0] if count == 1 else requests, timeout=30
                )
                data = r.json()
                if not isinstance(data, list):
                    data = [data]
                n = sum("tools" in d.get("result", {}) for d in data)
                if count == 1:
                    assert n == 1
                rows.append(
                    dict(
                        protocol=m.session.headers["MCP-Protocol-Version"],
                        sent=count,
                        http=r.status_code,
                        success=n,
                    )
                )
        finally:
            proc.terminate()
            proc.wait(timeout=15)
    write(Path(sys.argv[1]) / "batch.csv", rows)


if __name__ == "__main__":
    test()
