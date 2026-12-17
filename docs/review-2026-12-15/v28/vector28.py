"""Loopback conformance checks. No replies are returned to any experiment run."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from pathlib import Path
import time, json
from flight28 import Flights
from trial16 import write


def verify(client, dest):
    demo = next(
        t
        for t in json.loads(Path("data/lab-par-tasks.json").read_text())
        if t["id"] == "lab-par-overlap"
    )
    client.tool(
        "benchmark_init",
        dict(dataset="lab", task_id=demo["id"], run_id="capabilities"),
        control=True,
    )
    credentials = {}

    def invoke(n, args):
        return client.tool(
            "invoke", dict(name=n, arguments=args, credentials=credentials)
        )

    for op in demo["gold"][0]["steps"][0]:
        assert op["name"] == "auth_login"
        response = invoke(op["name"], op["arguments"])
        assert response["ok"]
        credentials[op["arguments"]["app"]] = response["value"]["session"]
    rows = []
    for n in ["bank_get_balance", "shop_get_item", "shop_get_price", "shop_get_stock"]:
        if n.startswith("shop"):
            key, ids = "sku", ["sku-desk", "sku-chair"]
        else:
            key, ids = "account", ["checking", "savings"]
        for form, item in [
            ("single", ids[0]),
            ("array", ids),
            ("joined", ",".join(ids)),
        ]:
            r = invoke(n, {key: item})
            rows.append(
                dict(
                    tool=n,
                    input=form,
                    success=int(r["ok"]),
                    status=r.get("error_code", "ok"),
                )
            )
            assert r["ok"] == (form == "single")
    write(dest / "vector.csv", rows)

    # Load test the primitive with eight dispatches of one operation, holding the
    # owner until all followers arrive. Independent real operations stay distinct.
    def fetch():
        return invoke("shop_get_price", {"sku": "sku-desk"})

    out = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        for trial in range(12):
            f = Flights()
            start = client.metrics["mcp_requests"]
            base = [fetch() for _ in range(8)]
            mid = client.metrics["mcp_requests"]
            ready = Event()

            def owner():
                ready.set()
                until = time.monotonic() + 5
                while f.joins < 7 and time.monotonic() < until:
                    time.sleep(0.001)
                assert f.joins == 7
                return fetch()

            head = pool.submit(f.execute, trial, owner)
            assert ready.wait(5)
            jobs = [head] + [pool.submit(f.execute, trial, fetch) for i in range(7)]
            actual = [j.result(timeout=10) for j in jobs]
            stop = client.metrics["mcp_requests"]
            assert (
                all(r["ok"] for r in actual)
                and actual == base
                and (mid - start, stop - mid) == (8, 1)
            )
            assert f.execute(trial, fetch) == base[0]
            assert client.metrics["mcp_requests"] == stop + 1
            out.append(
                dict(
                    trial=trial,
                    baseline=mid - start,
                    same_operation=stop - mid,
                    joins=f.joins,
                    subsequent=1,
                )
            )
    write(dest / "synthetic.csv", out)
