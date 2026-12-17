"""Component stress test with an independent simple balance/session oracle."""

import csv
import json
import os
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from exp_core.lab.change_feed import ChangeFeed, Publisher
from exp_core.lab.revision import RevisionFeed, RevisionPublisher, HEADER
from exp_core.lab.world import TOOLS
from exp_core.scheduler import Scheduler
from exp_core.scheduler_policy import resolve


def simulate(arm, fault, seed=20261116, n=2000):
    rng = random.Random(seed)
    runtime = Scheduler(resolve("unified_team"), clock=lambda: 0)
    tokens = {}
    if arm == "revision":
        feed = RevisionFeed()
        pub = RevisionPublisher(feed.fd)
    elif arm == "validated":
        feed = ChangeFeed()
        feed.fd, writer = os.pipe()
        os.set_blocking(feed.fd, False)
        pub = Publisher(writer)
    else:
        raise ValueError(arm)
    feed.subscribed = True
    balances = {str(i): 500 for i in range(20)}
    authorized = True

    def login():
        nonlocal authorized
        authorized = True
        tokens["bank"] = "local"
        runtime.save_credential("bank", "alice", [], "local", 3600, principal="bank")

    stats = dict(
        arm=arm,
        fault=fault,
        seed=seed,
        planned=n,
        completed=0,
        reads=0,
        hits=0,
        stale=0,
        revoked=0,
        stale_reference=0,
        revoked_reference=0,
        corruptions=0,
        stops=0,
        resets=0,
        max_batch=0,
    )

    def observe(key):
        runtime.call(
            "balance",
            {"account": key},
            lambda: (
                pub.track(TOOLS["bank_get_balance"], {"account": key}),
                balances[key],
            )[1],
            readonly=True,
            scope="test",
            meta={
                "app": "bank",
                "principal": "bank",
                "server": "lab",
                "reads": ["bank/balance/" + key],
                "fresh_class": "slow",
            },
        )

    login()
    for key in balances:
        observe(key)
    try:
        for i in range(n):
            key = str(rng.randrange(len(balances)))
            prior = pub.sequence
            if fault == "burst":
                for _ in range(2048):
                    pub("revoke", "bank")
                authorized = False
            elif fault == "oversize":
                for j in range(160):
                    k = f"other-{j}"
                    pub.track(TOOLS["bank_get_balance"], {"account": k})
                    pub("resources", "bank/balance/" + k)
                pub("revoke", "bank")
                authorized = False
            elif i % 23 == 0 and fault != "lost_balance":
                authorized = False
                pub("revoke", "bank")
            elif i % 3 or fault == "lost_balance":
                balances[key] += 1
                pub("resources", "bank/balance/" + key)
            pub.commit()
            if pub.sequence > prior and fault.startswith("lost_"):
                # Simulate loss of the final payload without a later event.
                # Revision header is the independent authoritative commit.
                if arm == "validated":
                    os.read(feed.fd, 65536)
                else:
                    os.pwrite(feed.fd, b"!", HEADER.size)
                stats["corruptions"] += 1
            stats["max_batch"] = max(stats["max_batch"], pub.sequence - prior)
            feed.drain(runtime, tokens)
            for identity, value in runtime.iter_valid_reads():
                account = json.loads(identity)[2]["account"]
                if not authorized:
                    stats["revoked_reference"] += 1
                elif balances[account] != value:
                    stats["stale_reference"] += 1
            if not authorized and "bank" in tokens:
                if list(runtime.iter_valid_reads()):
                    stats["revoked"] += 1
            if not authorized or "bank" not in tokens:
                login()
            # Inspect a demand read separately. Never use the oracle to direct
            # cache admission or dispatch. An invalid session was measured above.
            value = runtime.call(
                "balance",
                {"account": key},
                lambda: (
                    pub.track(TOOLS["bank_get_balance"], {"account": key}),
                    balances[key],
                )[1],
                readonly=True,
                scope="test",
                meta={
                    "app": "bank",
                    "principal": "bank",
                    "server": "lab",
                    "reads": ["bank/balance/" + key],
                    "fresh_class": "slow",
                },
            )
            stats["reads"] += 1
            stats["stale"] += int(value != balances[key])
            stats["completed"] += 1
    except (RuntimeError, BlockingIOError) as e:
        stats["stops"] += 1
        stats["reason"] = type(e).__name__
    finally:
        stats.setdefault("reason", "")
        stats["hits"] = runtime.stats["M2_hits"]
        stats["resets"] = getattr(feed, "resets", 0)
        feed.close()
        if arm == "validated":
            os.close(writer)
    return stats


if __name__ == "__main__":
    with Path(sys.argv[1]).open("w") as f:
        writer = None
        for name, n in (
            ("healthy", 2000),
            ("lost_balance", 100),
            ("lost_mixed", 200),
            ("burst", 20),
            ("oversize", 20),
        ):
            for arm in ("validated", "revision"):
                row = simulate(arm, name, n=n)
                if not writer:
                    writer = csv.DictWriter(
                        f, fieldnames=list(row), lineterminator="\n"
                    )
                    writer.writeheader()
                writer.writerow(row)
                f.flush()
