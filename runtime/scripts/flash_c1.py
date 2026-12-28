#!/usr/bin/env python3
"""C1 protocol, shared by every method. Retain unambiguous DSML calls and meter every attempt."""

import io
import json
import re
import sys

import flash_opencode as original

original_calls = original.dsml_calls


def unambiguous(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate key")
    return obj


def reject_constant(value):
    raise ValueError("not JSON")


def decode(text):
    if "DSML" not in text:
        return None
    tag = original._TAG
    m = re.fullmatch(
        rf"\s*<{tag}(?:function_)?calls\s*>\s*(.*?)\s*</(?:{tag})?(?:function_)?calls\s*>\s*",
        text,
        re.S,
    )
    if m and m[1][:1] in ("{", "["):
        try:
            data = json.loads(
                m[1], object_pairs_hook=unambiguous, parse_constant=reject_constant
            )
        except ValueError:
            return None
        calls = data if isinstance(data, list) else [data]
        if calls and all(
            isinstance(c, dict)
            and set(c) == {"name", "arguments"}
            and isinstance(c["name"], str)
            and c["name"].strip()
            and isinstance(c["arguments"], dict)
            for c in calls
        ):
            return calls
        return None
    return original_calls(text)


# Interface only. No task entity, no hint about caching or action selection.
FORMAT = '\n\nOutput protocol: Respond in plain JSON only. No XML, DSML, markup or native tools. Return a single JSON object with keys "calls" (array of objects with "name" and "arguments"), "done" (boolean), and "answer" (string).'
if __name__ == "__main__":
    original.dsml_calls = decode
    sys.stdin = io.StringIO(sys.stdin.read() + FORMAT)
    raise SystemExit(original.main(sys.argv[1:]))
