"""Co-located, one-client lab only. One bounded change batch per commit.

The writer completes before the boundary RPC returns and cannot mutate again
until the next RPC. A reader checks the committed sequence even if no event
arrived. This is NOT a network watch and not usable with concurrent writers.
"""
import json
import os
import re
import struct
import subprocess
import tempfile
import zlib

from exp_core.lab.change_feed import Publisher
from exp_core.scheduler import resource_id

HEADER = struct.Struct(">QII")  # generation, payload bytes, CRC32
LIMIT = 4096


class RevisionPublisher(Publisher):
    def __init__(self, fd):
        self.fd = fd
        self.sequence = 0
        self.tracked = set()
        self.unscoped = False
        self.pending = set()

    def __call__(self, kind, *keys):
        if kind == "resources":
            if self.unscoped:
                kind = "reset"
            else:
                for key in keys:
                    if key in self.tracked:
                        self.tracked.remove(key)
                        self.pending.add(("resource", resource_id(key)))
                return
        if kind in ("reset", "catalog"):
            self.tracked.clear()
            self.unscoped = False
        self.pending.add((kind, keys[0] if kind == "revoke" else ""))

    def commit(self):
        if not self.pending:
            return
        payload = json.dumps(sorted(self.pending), separators=(",", ":")).encode()
        if len(payload) > LIMIT:
            # Coarsen data invalidation before dropping any auth information.
            hard = {e for e in self.pending if e[0] != "resource"} | {("reset", "")}
            payload = json.dumps(sorted(hard), separators=(",", ":")).encode()
            if len(payload) > LIMIT:
                payload = b'[["all",""]]'
            self.tracked.clear()
        self.sequence += 1
        header = HEADER.pack(self.sequence, len(payload), zlib.crc32(payload))
        # The mutation RPC must fail if its revision cannot be published.
        if (os.pwrite(self.fd, payload, HEADER.size) != len(payload)
                or os.pwrite(self.fd, header, 0) != HEADER.size):
            raise RuntimeError("incomplete revision commit")
        self.pending.clear()


class RevisionFeed:
    protocol = "lab-revision-v1"

    def __init__(self):
        self.file = tempfile.TemporaryFile()
        self.fd = self.file.fileno()
        os.ftruncate(self.fd, HEADER.size + LIMIT)
        self.sequence = self.size = self.checks = self.resets = 0
        self.subscribed = False
        self.header = bytes(HEADER.size)
        self.audiences = {}

    def audience(self, speaker, task):
        return self.audiences.setdefault((speaker, task), Evidence())

    def launch(self, command, **kwargs):
        try:
            return subprocess.Popen([*command, "--revision-fd", str(self.fd)],
                                    pass_fds=(self.fd,), **kwargs)
        except BaseException:
            self.close()
            raise

    def close(self):
        self.file.close()

    def drain(self, runtime, tokens):
        if not self.subscribed:
            return
        self.checks += 1
        raw = os.pread(self.fd, HEADER.size, 0)
        if len(raw) != HEADER.size:
            raise RuntimeError("missing revision header")
        seq, length, checksum = HEADER.unpack(raw)
        if seq < self.sequence or length > LIMIT:
            raise RuntimeError("invalid revision header")
        if seq == self.sequence:
            if raw != self.header:
                raise RuntimeError("inconsistent revision header")
            return
        payload = os.pread(self.fd, length, HEADER.size)
        self.size += len(payload) + HEADER.size
        if (seq != self.sequence + 1 or len(payload) != length
                or zlib.crc32(payload) != checksum):
            events = [["all", ""]]
        else:
            events = json.loads(payload)
            if not isinstance(events, list) or not events:
                raise RuntimeError("empty revision")
        resources = set()
        for kind, key in events:
            if kind == "resource" and re.fullmatch("[0-9a-f]{64}", key):
                resources.add(key)
            elif kind == "revoke" and isinstance(key, str) and key:
                tokens.pop(key, None)
                runtime.invalidate_authorization(key)
            elif kind in ("directory", "catalog", "reset", "all") and key == "":
                if kind in ("directory", "catalog", "all"):
                    runtime.notify_list_changed("lab")
                if kind != "directory":
                    runtime.notify_data_changed("lab")
                if kind == "all":
                    self.resets += 1
                    tokens.clear()
                    runtime.invalidate_authorization()
            else:
                raise RuntimeError("invalid revision payload")
        if resources:
            runtime.notify_data_changed("lab", resources)
        for audience in self.audiences.values():
            audience.invalidate(events)
        self.sequence = seq
        self.header = raw


class Evidence:
    """Track only observations this speaker was given. Never reprint a value,
    argument, credential or a different speaker's call in a reminder."""
    def __init__(self):
        self.observed = {}
        self.pending = set()

    def remember(self, identity, name, subject, meta, turn, ordinal):
        dependencies = {("resource", resource_id(r)) for r in meta["reads"]}
        if meta["principal"]:
            dependencies.add(("revoke", meta["principal"]))
        self.observed[identity] = (name, subject, dependencies, turn, ordinal)
        self.pending.discard(identity)

    def invalidate(self, events):
        # Only an external change creates a reminder. Normal writes already
        # have their own result, M2 invalidation and post-write prefetch.
        changes = {tuple(event) for event in events}
        all_data = any(kind in ("reset", "all", "catalog") for kind, _ in changes)
        for key, (_, _, dependencies, _, _) in self.observed.items():
            if all_data or changes.intersection(dependencies):
                self.pending.add(key)

    def notice(self, access, turn, published, scopes):
        if not self.pending:
            return ""
        outdated = []
        for key, (name, subject, _, when, ordinal) in self.observed.items():
            if (key not in self.pending or key in published or json.loads(key)[0] not in scopes
                    or subject != access.subject_of(name)):
                continue
            where = "this turn" if when == turn else f"{turn-when} turn(s) ago"
            outdated.append(f"{name} (call {ordinal}, {where})")
        self.pending.clear()
        if not outdated:
            return ""
        affected = (", ".join(outdated) if len(outdated) <= 4
                    else "multiple calls, including " + ", ".join(outdated[-4:]))
        return ("Earlier observations invalidated: " + affected
                + ". Keep them only as historical values. For current data use a newer "
                  "confirmed result or read again. Never repeat a write to refresh a read.")
