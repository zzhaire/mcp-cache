"""Preserve the original position and lifetime checks. Treat mutable private identity as live."""

from contextlib import contextmanager
from unittest.mock import patch
from exp_core.access import Access
from route27 import SOURCE


@contextmanager
def binding():
    old = Access._lab_meta

    def meta(a, n, args, spec):
        original = old(a, n, args, spec)
        if (
            n == SOURCE
            and a.dataset == "lab"
            and spec.get("app") == "supervisor"
            and spec.get("kind") == "read"
            and spec.get("reads") == ["supervisor/state"]
        ):
            return dict(original, fresh_class="strict")
        return original

    with patch.object(Access, "_lab_meta", meta):
        yield
