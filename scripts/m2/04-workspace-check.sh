#!/usr/bin/env bash
# Run on .192 after the test task ends: bash scripts/m2/04-workspace-check.sh TASK_ID
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

[[ "$#" -eq 1 && "$1" =~ ^[0-9]+$ ]] || {
  echo "Usage: bash $0 TASK_ID" >&2; exit 2;
}
pod="$(worker_pod)"
data="$(task_json "$pod" "$1")"
status="$(printf '%s' "$data" | json_field status)"
[[ "$status" == succeeded || "$status" == failed ]] || {
  echo "Task must be finished; current status=$status" >&2; exit 1;
}
running="$(kubectl -n "$namespace" exec "$pod" -- \
  python -m stellawiki.task_status --running-count)"
[[ "$running" == 0 ]] || { echo "Other scans are running; retry after they finish" >&2; exit 1; }
left="$(kubectl -n "$namespace" exec "$pod" -- python -c \
  'from pathlib import Path; print(sum(1 for p in Path("/workspaces").glob("stellawiki-scan-*") if p.is_dir()))')"
[[ "$left" == 0 ]] || { echo "FAIL: $left temporary scan directories remain" >&2; exit 1; }

profile="$(printf '%s' "$data" | json_field has_profile)"
commit="$(printf '%s' "$data" | json_field commit_id)"
if [[ "$status" == succeeded ]]; then
  [[ "$profile" == True && "$commit" =~ ^[0-9a-f]{40}$ ]] || {
    echo "FAIL: succeeded task lacks profile or 40-character commit" >&2; exit 1;
  }
fi
echo "PASS task=$1 status=$status profile=$profile temp_dirs=0"
[[ "$status" == succeeded ]] && echo "commit=$commit"
