#!/usr/bin/env python3
"""Generate a low-cost repository profile without starting StellaWiki services."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "backend" / "src"))

from stellawiki.analyzers.profiler import RepositoryProfiler  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Inventory languages, build systems, modules and common frameworks."
    )
    parser.add_argument("repository", help="Local repository directory")
    parser.add_argument("--output", help="Optional JSON output file")
    args = parser.parse_args()

    result = RepositoryProfiler().profile(args.repository).to_dict()
    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(rendered + "\n", encoding="utf-8")
    else:
        print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
