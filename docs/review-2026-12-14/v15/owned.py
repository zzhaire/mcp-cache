"""Resolve 'every account that belongs to me' using the live owner field."""

import re
from hostplan import HostPlan, BAL, ACCOUNTS, ITEM, ids
from respond import Response, normalize


def mine(rows, subject):
    if (
        not ids(ACCOUNTS, rows)
        or not subject
        or not re.fullmatch(r"bank\+[A-Za-z0-9_-]+", subject)
    ):
        return []
    if any(not re.fullmatch(r"[A-Za-z0-9_-]+", r["owner"]) for r in rows):
        return []
    return [r for r in rows if "bank+" + r["owner"] == subject]


class OwnedResult(Response):
    def capture(self, n, a, r):
        if n == ACCOUNTS and self.want:
            r = mine(r, self.access.subject_of(BAL))
        return super().capture(n, a, r)


class OwnedPlan(HostPlan):
    def begin(self, q, host, speaker, task, tools, already_selected):
        normalized = normalize(q)
        if q != normalized and "sign in only if an app asks for it." in q:
            m = re.match(
                r"Credentials for the bank and the shop: username ([\w-]+),", q
            )
            if (
                m
                and host.subject_of(BAL) == "bank+" + m[1]
                and host.subject_of(ITEM) == "shop+" + m[1]
            ):
                q = normalized
        super().begin(q, host, speaker, task, tools, already_selected)

    def observe(self, batch):
        if hasattr(self, "host"):
            batch = [
                (
                    c,
                    (
                        mine(r, self.host.subject_of(BAL))
                        if c["name"] == ACCOUNTS and isinstance(r, list)
                        else r
                    ),
                )
                for c, r in batch
            ]
        super().observe(batch)
