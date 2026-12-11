#!/usr/bin/env python3
"""Export the versioned fixture as a standalone, local Git repository."""

from __future__ import annotations

import argparse
import shutil
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "test-projects" / "synthetic-revolution"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path, help="New directory for the independent repository")
    args = parser.parse_args()
    output = args.output.expanduser().resolve()
    if output.exists():
        parser.error(f"refusing to overwrite existing path: {output}")
    if SOURCE in output.parents or output == SOURCE:
        parser.error("output must be outside the fixture source")
    output.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(SOURCE, output)
    subprocess.run(["git", "init", "-b", "main", str(output)], check=True)
    subprocess.run(["git", "-C", str(output), "add", "--all"], check=True)
    subprocess.run([
        "git", "-C", str(output),
        "-c", "user.name=StellaWiki Fixture",
        "-c", "user.email=fixture@example.invalid",
        "commit", "-m", "Initial synthetic repository",
    ], check=True)
    commit = subprocess.check_output(
        ["git", "-C", str(output), "rev-parse", "HEAD"], text=True
    ).strip()
    print(f"standalone repository: {output}\ncommit: {commit}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
