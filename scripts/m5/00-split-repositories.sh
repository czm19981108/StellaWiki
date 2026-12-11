#!/usr/bin/env bash
# Validate the complete M5 repository list and split it into 5, 10, remainder.
# Usage: bash scripts/m5/00-split-repositories.sh m5-repositories.yaml
set -euo pipefail

[[ "$#" -eq 1 ]] || { echo "Usage: bash $0 REPOSITORIES_YAML" >&2; exit 2; }
input="$1"
[[ -f "$input" ]] || { echo "Repository file not found: $input" >&2; exit 1; }

if python3 -c 'import yaml' >/dev/null 2>&1; then
  python_bin=python3
elif /usr/bin/python3 -c 'import yaml' >/dev/null 2>&1; then
  python_bin=/usr/bin/python3
else
  echo "PyYAML is unavailable in both python3 and /usr/bin/python3" >&2
  exit 1
fi

"$python_bin" - "$input" <<'PY'
import os
from pathlib import Path
import sys

import yaml

source = Path(sys.argv[1])
data = yaml.safe_load(source.read_text(encoding="utf-8"))
items = data.get("repositories") if isinstance(data, dict) else None
assert isinstance(items, list), "top-level 'repositories' must be a list"
assert 30 <= len(items) <= 40, f"expected 30..40 repositories, got {len(items)}"

names = [item.get("name") for item in items if isinstance(item, dict)]
assert len(names) == len(items) and all(names), "every repository must have a name"
assert len(names) == len(set(names)), "duplicate repository names"
assert all(
    isinstance(item.get("ssh_url"), str)
    and item["ssh_url"].startswith(("ssh://", "git@"))
    for item in items
), "every repository must have an SSH URL"

batches = (items[:5], items[5:15], items[15:])
for index, batch in enumerate(batches, start=1):
    target = source.with_name(f"m5-batch-{index:02d}.yaml")
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_text(
        yaml.safe_dump(
            {"repositories": batch},
            allow_unicode=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    os.chmod(temporary, 0o600)
    os.replace(temporary, target)
    print(f"PASS {target} repositories={len(batch)}")
PY
