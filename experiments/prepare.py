"""Rebuild lab variants from installed benchmarks in an isolated copy of the runtime."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from runtime import HERE, ROOT, check


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "destination", type=Path, help="New private directory for reconstructed tasks"
    )
    args = parser.parse_args()
    dest = args.destination.resolve()
    config = Path(
        os.environ.get("MCP_EXPERIMENT_ENV", ROOT / "runtime/configs/environment.local.json")
    ).resolve()
    check(config.is_file(), "Missing benchmark settings. See docs/rerun.md")
    settings = json.loads(config.read_text())
    for key in ("appworld_python", "appworld_root", "tau2_python", "tau2_root"):
        check(
            key in settings
            and Path(settings[key]).is_absolute()
            and Path(settings[key]).exists(),
            f"Set {key} to an existing absolute path in your local configuration",
        )
    dest.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as tmp:
        lab = Path(tmp).resolve() / "runtime"
        shutil.copytree(
            ROOT / "runtime",
            lab,
            ignore=shutil.ignore_patterns(
                "__pycache__",
                "*.local.json",
                "*.env",
                "recon-*.json",
                "bfcl-*.json",
                "tau2-tasks.json",
                "appworld-tasks.json",
            ),
        )
        env = dict(os.environ, MCP_EXPERIMENT_ENV=str(config))
        for command in (["prepare"], ["recon-build", "bfcl", "tau2", "appworld"]):
            subprocess.run([sys.executable, "run", *command], cwd=lab, env=env, check=True)
        shutil.copyfile(lab / "data/tau2-tasks.json", dest / "tau2-tasks.json")
        for name in ("bfcl", "tau2", "appworld"):
            shutil.copyfile(
                lab / "data" / f"recon-{name}-tasks.json", dest / f"recon-{name}-tasks.json"
            )
    for suite in ("main", "ablation", "stability"):
        subprocess.run(
            [
                sys.executable,
                str(HERE / "run.py"),
                suite,
                "--arm",
                "Ours",
                "--data",
                str(dest),
            ],
            check=True,
        )


if __name__ == "__main__":
    main()
