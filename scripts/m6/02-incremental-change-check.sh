#!/usr/bin/env bash
# Usage: bash scripts/m6/02-incremental-change-check.sh ONE_REPO.yaml [TIMEOUT_SECONDS]
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

[[ "$#" -ge 1 && "$#" -le 2 ]] || {
  echo "Usage: bash $0 ONE_REPO.yaml [TIMEOUT_SECONDS]" >&2; exit 2;
}
input="$1"
timeout="${2:-14400}"
[[ -f "$input" && "$timeout" =~ ^[0-9]+$ ]] || exit 2

task_id="$(submit_one "$input" "$(worker_pod)")"
echo "incremental_task=$task_id"
wait_succeeded "$task_id" "$timeout"
report="$(incremental_report "$task_id")"
printf '%s\n' "$report" | python3 -m json.tool
printf '%s' "$report" | python3 -c '
import json, sys
x = json.load(sys.stdin)
assert x["status"] == "succeeded", x
assert x["scan_mode"] == "incremental", x
stats = x.get("build_stats") or {}
if isinstance(stats, str):
    stats = json.loads(stats)
total = stats.get("total_documents", 0)
reused = stats.get("reused_embeddings", 0)
assert stats.get("source_snapshot_id"), stats
assert total > 0 and 0 < reused <= total, stats
assert stats.get("generated_embeddings", 0) < total, stats
print("PASS changed commit reused unaffected summaries or embeddings")
'
