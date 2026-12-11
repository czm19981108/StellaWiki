#!/usr/bin/env bash
# Usage: bash scripts/m6/01-unchanged-commit-check.sh ONE_REPO.yaml [TIMEOUT_SECONDS]
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

[[ "$#" -ge 1 && "$#" -le 2 ]] || {
  echo "Usage: bash $0 ONE_REPO.yaml [TIMEOUT_SECONDS]" >&2; exit 2;
}
input="$1"
timeout="${2:-14400}"
[[ -f "$input" && "$timeout" =~ ^[0-9]+$ ]] || exit 2

baseline_task="$(submit_one "$input" "$(worker_pod)")"
echo "baseline_task=$baseline_task"
wait_succeeded "$baseline_task" "$timeout"

unchanged_task="$(submit_one "$input" "$(worker_pod)")"
echo "unchanged_task=$unchanged_task"
wait_succeeded "$unchanged_task" "$timeout"
report="$(incremental_report "$unchanged_task")"
printf '%s\n' "$report" | python3 -m json.tool
printf '%s' "$report" | python3 -c '
import json, sys
x = json.load(sys.stdin)
assert x["status"] == "succeeded", x
assert x["scan_mode"] == "unchanged", x
assert x["model_calls"] == 0, x
stats = x.get("reuse_stats") or {}
if isinstance(stats, str):
    stats = json.loads(stats)
assert stats.get("generated_summaries") == 0, stats
assert stats.get("generated_embeddings") == 0, stats
assert stats.get("reused_documents") == x.get("document_count"), x
print("PASS unchanged commit reused the published snapshot with zero model calls")
'
