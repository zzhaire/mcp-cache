"""Header normalization used only for the ablation review."""

import re


def header(text):
    # Normalize only unambiguous, named, semicolon-separated numeric pairs.
    # Keep the declared column and ID; do not infer missing labels from references.
    def pairs(m):
        return m[1] + ", ".join(
            f"[{i}]={v}" for i, v in re.findall(r"(\d+)\s*:\s*(\d+)", m[2])
        )

    text = re.sub(
        r"(\b(?:durations? \(s\)|like counts?)\s*:\s*)(\d+\s*:\s*\d+(?:;\s*\d+\s*:\s*\d+)+)(?=\.(?:\s|$)|\s*$)",
        pairs,
        text,
        flags=re.IGNORECASE,
    )
    return re.sub(
        r"\(\s*(?:song[ _])?id\s*:\s*(?=[a-z_ ]+,[a-z_ ]+,[a-z_ ]+\))",
        "(",
        text,
        flags=re.IGNORECASE,
    )
