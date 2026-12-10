"""How many prompt bytes would a smaller tool spec save? (2026-12-09)

The tool listing is 13.5%-19.7% of the prompt (``docs/catalog-disclosure.md``).
Partial disclosure tries to send fewer tools; this measures the other axis --
send the same tools in fewer bytes. Nothing here hides a tool or adds a step,
the two things that went wrong with the two-stage prototype, so a saving found
here carries no correctness risk by construction.

Each transform below is lossless unless its row says otherwise: the agent can
still read every tool, its purpose and its arguments.

usage: python scripts/spec_compression_estimate.py [--runs results/smoke-v3-exp1]
"""
import argparse
import glob
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from exp_core.lab.domains import make_world  # noqa: E402

BYTES_PER_TOKEN = 4.0
TIGHT = (",", ":")


def entries(tools):
    """The listing as ``runner.py`` builds it."""
    return [{"name": tool["name"], "description": tool["description"],
             "parameters": tool["parameters"]} for tool in tools]


def as_is(tools):
    # json.dumps' default separators put a space after every comma and colon.
    return json.dumps(entries(tools))


def tight(tools):
    return json.dumps(entries(tools), separators=TIGHT)


def no_required(tools):
    """Drop ``required`` where it just repeats every property name.

    Lossless only with one sentence in the preamble ("every parameter is
    required unless the description says otherwise"); where ``required`` is a
    real subset it is kept.
    """
    out = []
    for tool in entries(tools):
        parameters = dict(tool["parameters"])
        if set(parameters.get("required") or ()) == set(parameters.get("properties") or ()):
            parameters.pop("required", None)
        out.append({**tool, "parameters": parameters})
    return json.dumps(out, separators=TIGHT)


def no_object_wrapper(tools):
    """Also drop the constant ``"type": "object"`` and the properties nesting.

    ``{"type":"object","properties":{"line":{"type":"string"}},...}`` becomes
    ``{"line":"string"}``. Lossless for these catalogs, where every parameter
    schema is a flat named type; a nested schema would be kept whole.
    """
    out = []
    for tool in entries(tools):
        parameters = tool["parameters"]
        properties = parameters.get("properties")
        flat = None
        if parameters.get("type") == "object" and isinstance(properties, dict):
            flat, ok = {}, True
            for key, schema in properties.items():
                if isinstance(schema, dict) and set(schema) == {"type"}:
                    flat[key] = schema["type"]
                else:
                    ok = False
                    break
            if not ok:
                flat = None
        if flat is None:
            out.append(tool)
            continue
        entry = {"name": tool["name"], "description": tool["description"],
                 "args": flat}
        optional = sorted(set(properties) - set(parameters.get("required") or properties))
        if optional:
            entry["optional"] = optional
        out.append(entry)
    return json.dumps(out, separators=TIGHT)


def first_sentence(tools):
    """LOSSY: keep only the first sentence of every description."""
    out = []
    for tool in json.loads(no_object_wrapper(tools)):
        text = tool["description"]
        cut = text.find(". ")
        out.append({**tool, "description": text if cut < 0 else text[:cut + 1]})
    return json.dumps(out, separators=TIGHT)


FORMS = (("as_is", as_is, "现在的行为"),
         ("tight_json", tight, "无损：json 分隔符去空格"),
         ("no_required", no_required, "无损*：required 与全部参数相同时省略"),
         ("flat_args", no_object_wrapper, "无损*：去掉 object/properties 包装"),
         ("first_sentence", first_sentence, "有损：描述只留第一句"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", default="results/smoke-v3-exp1")
    parser.add_argument("--method", default="ours")
    parser.add_argument("--out")
    args = parser.parse_args()

    tasks = {}
    for path in sorted((ROOT / "data").glob("recon-*-tasks.json")):
        loaded = json.loads(path.read_text(encoding="utf-8"))
        tasks.update(loaded if isinstance(loaded, dict)
                     else {task["id"]: task for task in loaded})

    measured = {}
    for path in sorted(glob.glob(f"{ROOT / args.runs}/**/*.result.json", recursive=True)):
        row = json.loads(Path(path).read_text(encoding="utf-8"))
        if row.get("dataset") != "lab" or row.get("status") != "completed":
            continue
        if row.get("method") != args.method:
            continue
        measured.setdefault(row["task_id"], []).append(
            (row.get("model_calls") or 0, row.get("input_tokens") or 0))

    totals = defaultdict(float)
    families = defaultdict(lambda: defaultdict(float))
    for task_id, runs in sorted(measured.items()):
        task = tasks.get(task_id)
        if task is None:
            continue
        world = make_world(task)
        try:
            tools = world.catalog()["tools"]
        finally:
            world.close()
        calls = sum(call for call, _ in runs) / len(runs)
        tokens = sum(token for _, token in runs) / len(runs)
        family = task.get("family")
        families[family]["input_tokens"] += tokens
        totals["input_tokens"] += tokens
        for name, form, _ in FORMS:
            listing = len(form(tools)) * calls / BYTES_PER_TOKEN
            families[family][name] += listing
            totals[name] += listing

    lines = ["# 工具 spec 压缩的离线估算（smoke-v2 24 例）", "",
             "每一行是一种写法，数字是清单在 input token 里占的份额"
             f"（清单字节 x 实测调模型次数 / {BYTES_PER_TOKEN:g}，除以实测 input token）。",
             "带 * 的无损需要在 preamble 里加一句话说明约定。", "",
             "| 写法 | 说明 | 占 input token | 相对现在省 |",
             "|---|---|---:|---:|"]
    base = totals["as_is"]
    for name, _, note in FORMS:
        share = totals[name] / totals["input_tokens"] * 100
        saved = (totals[name] - base) / totals["input_tokens"] * 100
        lines.append(f"| `{name}` | {note} | {share:.1f}% | "
                     + ("—" if name == "as_is" else f"**{saved:+.1f}%**") + " |")

    lines += ["", "## 分族", "",
              "| 族 | " + " | ".join(f"`{name}`" for name, _, _ in FORMS) + " |",
              "|---|" + "---:|" * len(FORMS)]
    for family in sorted(families, key=lambda key: -families[key]["input_tokens"]):
        cells = [family]
        own = families[family]
        for name, _, _ in FORMS:
            cells.append(f"{own[name] / own['input_tokens'] * 100:.1f}%")
        lines.append("| " + " | ".join(cells) + " |")

    text = "\n".join(lines) + "\n"
    print(text)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
