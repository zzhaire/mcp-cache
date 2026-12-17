"""Separate loopback capability probes. They never run inside benchmark tasks."""

from exp_core.runner import free_port, wait_server, MCP
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess, sys, json
from trial16 import write


def probe(dest):
    rows = []
    port = free_port()
    with TemporaryDirectory() as temp, open(Path(temp) / "log", "w") as log:
        proc = subprocess.Popen(
            [sys.executable, "-m", "exp_core.adapters.server", "--port", str(port)],
            stdout=log,
            stderr=log,
        )
        try:
            wait_server(proc, port)
            m = MCP(port, Path(temp) / "trace")
            m.initialize()
            names = {x["name"]: x for x in m.rpc("tools/list")["tools"]}
            fields = names["invoke"]["inputSchema"]["properties"]
            print(
                "invoke",
                fields["name"].get("type"),
                fields["arguments"].get("type"),
                sorted(names),
            )
            print("negotiated", m.session.headers["MCP-Protocol-Version"])
            assert "lab_list_and_subscribe" not in names
            for size in (1, 2, 4, 8):
                batch = [
                    dict(jsonrpc="2.0", method="ping", params={}, id=100 + i)
                    for i in range(size)
                ]
                r = m.session.post(
                    m.url, json=batch[0] if size == 1 else batch, timeout=10
                )
                j = r.json()
                results = j if isinstance(j, list) else [j]
                rows.append(
                    dict(
                        version=m.session.headers["MCP-Protocol-Version"],
                        messages=size,
                        http_status=r.status_code,
                        results=sum("result" in x for x in results),
                        error=results[0].get("error", {}).get("code", ""),
                    )
                )
            from vector28 import verify

            verify(m, dest)
        finally:
            proc.terminate()
            proc.wait(timeout=10)
    write(dest / "protocol.csv", rows)


if __name__ == "__main__":
    probe(Path(sys.argv[1]))
