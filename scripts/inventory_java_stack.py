#!/usr/bin/env python3
"""Produce aggregate-only Java stack statistics for an internal source tree."""

from __future__ import annotations

import argparse
import json
import os
import re
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from typing import Iterable


IGNORED_DIRECTORIES = {
    ".git", ".gradle", ".idea", ".next", ".venv", "build", "dist",
    "node_modules", "target", "vendor",
}
ANNOTATION_PATTERN = re.compile(r"(?m)^\s*@([A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*)")
IMPORT_PATTERN = re.compile(r"(?m)^\s*import\s+(?:static\s+)?([\w.]+)")
EXTENDS_PATTERN = re.compile(r"\b(?:class|interface)\s+\w+(?:<[^>{}]+>)?\s+extends\s+([\w.$]+)")


def files_below(root: Path, suffix: str) -> Iterable[Path]:
    for current_root, directories, filenames in os.walk(root):
        directories[:] = [name for name in directories if name not in IGNORED_DIRECTORIES]
        for filename in filenames:
            if filename.lower().endswith(suffix):
                yield Path(current_root, filename)


def maven_dependencies(root: Path) -> tuple[Counter[str], int]:
    dependencies: Counter[str] = Counter()
    pom_count = 0
    for pom in files_below(root, "pom.xml"):
        pom_count += 1
        try:
            xml_root = ET.parse(pom).getroot()
        except (ET.ParseError, OSError):
            continue
        namespace = xml_root.tag.split("}", 1)[0] + "}" if xml_root.tag.startswith("{") else ""
        for dependency in xml_root.findall(f".//{namespace}dependency"):
            group = dependency.findtext(f"{namespace}groupId", default="").strip()
            artifact = dependency.findtext(f"{namespace}artifactId", default="").strip()
            if group and artifact:
                dependencies[f"{group}:{artifact}"] += 1
    return dependencies, pom_count


def java_signals(root: Path) -> tuple[dict[str, Counter[str]], int, int]:
    annotations: Counter[str] = Counter()
    imports: Counter[str] = Counter()
    base_types: Counter[str] = Counter()
    java_files = 0
    unreadable_files = 0
    for path in files_below(root, ".java"):
        java_files += 1
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            unreadable_files += 1
            continue
        annotations.update(match.rsplit(".", 1)[-1] for match in ANNOTATION_PATTERN.findall(text))
        imports.update(IMPORT_PATTERN.findall(text))
        base_types.update(EXTENDS_PATTERN.findall(text))
    return {"annotations": annotations, "imports": imports, "base_types": base_types}, java_files, unreadable_files


def top(counter: Counter[str], limit: int) -> list[dict[str, object]]:
    return [{"name": name, "count": count} for name, count in counter.most_common(limit)]


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Scan Java repositories and output aggregate counts only; no source or file paths."
    )
    parser.add_argument("root", help="Parent directory containing one or more repositories")
    parser.add_argument("--top", type=int, default=100, help="Maximum entries per ranking")
    parser.add_argument("--output", help="Optional JSON output file")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    if not root.is_dir():
        parser.error(f"directory does not exist: {root}")
    dependencies, pom_count = maven_dependencies(root)
    signals, java_files, unreadable_files = java_signals(root)
    output = {
        "scope": {
            "java_files": java_files,
            "pom_files": pom_count,
            "unreadable_java_files": unreadable_files,
        },
        "maven_dependencies": top(dependencies, args.top),
        "annotations": top(signals["annotations"], args.top),
        "imports": top(signals["imports"], args.top),
        "base_types": top(signals["base_types"], args.top),
        "privacy_note": "Aggregate names may still expose internal package or framework names; review before export.",
    }
    rendered = json.dumps(output, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(rendered + "\n", encoding="utf-8")
    else:
        print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
