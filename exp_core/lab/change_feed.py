"""Opt-in lab extension. A dedicated, ordered local pipe models server push.

The lab is single-client. Changes commit synchronously before the triggering
RPC returns. This ordering is essential and is not guaranteed by ordinary MCP.
"""
import json
import os
import re
import subprocess

from exp_core.access import _expand
from exp_core.scheduler import resource_id


class Publisher:
    def __init__(self, fd):
        self.fd = fd
        self.sequence = 0
        self.tracked = set()
        self.unscoped = False
        os.set_blocking(fd, False)

    def commit(self):
        """Pipe notifications are already written individually."""

    def track(self, spec, arguments):
        # Track real invocations only, never measurement reads. Failed calls
        # can also leave a reusable failure record on the host.
        if not spec or spec["kind"] not in ("read", "write"):
            return
        templates = [*spec.get("reads", ()), *spec.get("affects", ())]
        resources = _expand(templates, arguments)
        if len(resources) != len(templates) or (not resources and spec.get("fresh_class") != "strict"):
            self.unscoped = True
        self.tracked.update(resources)

    def __call__(self, kind, *keys):
        if kind == "resources":
            if self.unscoped:
                kind, keys = "reset", ()
            else:
                keys = [key for key in keys if key in self.tracked]
                if not keys:
                    return
                self.tracked.difference_update(keys)
                keys = [resource_id(key) for key in keys]
        if kind in ("reset", "catalog"):
            self.tracked.clear()
            self.unscoped = False
        self.sequence += 1
        data = (json.dumps([self.sequence, kind, keys], separators=(",", ":")) + "\n").encode()
        # Never wait for the host while it is itself waiting for an RPC.
        # A full pipe fails the run, as does any incomplete frame.
        if os.write(self.fd, data) != len(data):
            raise RuntimeError("incomplete change notification")


class ChangeFeed:
    protocol = "lab-change-v1"

    def __init__(self):
        self.fd = None
        self.subscribed = False
        self.sequence = self.size = 0

    def launch(self, command, **kwargs):
        self.fd, writer = os.pipe()
        try:
            os.set_blocking(self.fd, False)
            return subprocess.Popen([*command, "--change-fd", str(writer)],
                                    pass_fds=(writer,), **kwargs)
        except BaseException:
            self.close()
            raise
        finally:
            os.close(writer)

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def drain(self, runtime, tokens):
        # Called at the two boundaries where external state can change,
        # including *between* the calls in one agent decision.
        data = bytearray()
        while True:
            try:
                chunk = os.read(self.fd, 65536)
            except BlockingIOError:
                break
            if not chunk:
                raise RuntimeError("change feed disconnected")
            self.size += len(chunk)
            data.extend(chunk)
        if data and not data.endswith(b"\n"):
            raise RuntimeError("truncated change notification")
        for frame in data.splitlines():
            seq, kind, keys = json.loads(frame)
            if type(seq) is not int or seq != self.sequence + 1 or not isinstance(keys, list):
                raise RuntimeError("invalid change sequence")
            self.sequence = seq
            if kind == "revoke" and len(keys) == 1 and isinstance(keys[0], str) and keys[0]:
                tokens.pop(keys[0], None)
                runtime.invalidate_authorization(keys[0])
            elif kind == "resources" and keys and all(
                    re.fullmatch("[0-9a-f]{64}", key) for key in keys):
                runtime.notify_data_changed("lab", set(keys))
            elif kind in ("catalog", "directory", "reset") and not keys:
                if kind in ("catalog", "directory"):
                    runtime.notify_list_changed("lab")
                if kind != "directory":
                    runtime.notify_data_changed("lab")
            else:
                raise RuntimeError("invalid change notification")
