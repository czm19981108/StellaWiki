#!/usr/bin/env bash
set -euo pipefail

source "$(dirname "${BASH_SOURCE[0]}")/../m2/common.sh"

wait_succeeded() {
  local task_id="$1" timeout="$2" started status
  started="$(date +%s)"
  while true; do
    status="$(task_json "$(worker_pod)" "$task_id" | json_field status)"
    if [[ "$status" == succeeded ]]; then
      return 0
    fi
    if [[ "$status" == failed ]]; then
      echo "task $task_id failed" >&2
      task_json "$(worker_pod)" "$task_id" >&2
      return 1
    fi
    if (( $(date +%s) - started >= timeout )); then
      echo "timed out waiting for task $task_id; status=$status" >&2
      return 1
    fi
    sleep 10
  done
}

incremental_report() {
  kubectl -n "$namespace" exec "$(worker_pod)" -- \
    python -m stellawiki.incremental_report --id "$1" --json
}
