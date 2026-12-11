#!/usr/bin/env bash
# Run on .192: bash scripts/m2/01-small-repo.sh repos.yaml [succeeded|failed|--no-wait]
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

[[ "$#" -ge 1 && "$#" -le 2 ]] || {
  echo "Usage: bash $0 ONE_REPO.yaml [succeeded|failed|--no-wait]" >&2; exit 2;
}
expected="${2:-succeeded}"
[[ "$expected" == succeeded || "$expected" == failed || "$expected" == --no-wait ]] || exit 2
timeout="${M2_TIMEOUT_SECONDS:-900}"
[[ "$timeout" =~ ^[0-9]+$ ]] || { echo "Invalid M2_TIMEOUT_SECONDS" >&2; exit 2; }

pod="$(worker_pod)"
task_id="$(submit_one "$1" "$pod")"
if [[ "$expected" == --no-wait ]]; then
  echo "task=$task_id submitted; check while running"
  exit 0
fi
echo "task=$task_id; waiting for $expected"
start="$(date +%s)"
previous=""
while true; do
  pod="$(worker_pod)"
  data="$(task_json "$pod" "$task_id")"
  status="$(printf '%s' "$data" | json_field status)"
  attempts="$(printf '%s' "$data" | json_field attempts)"
  summary="$status attempts=$attempts"
  if [[ "$summary" != "$previous" ]]; then
    echo "$summary"
    previous="$summary"
  fi
  if [[ "$status" == succeeded || "$status" == failed ]]; then
    [[ "$status" == "$expected" ]] || { echo "Unexpected final status" >&2; exit 1; }
    if [[ "$status" == succeeded ]]; then
      branch="$(printf '%s' "$data" | json_field branch)"
      commit="$(printf '%s' "$data" | json_field commit_id)"
      [[ -n "$branch" && "$commit" =~ ^[0-9a-f]{40}$ ]] || {
        echo "Missing branch or 40-character commit" >&2; exit 1;
      }
      echo "PASS branch=$branch commit=$commit"
    else
      maximum="$(printf '%s' "$data" | json_field max_attempts)"
      [[ "$attempts" == "$maximum" ]] || { echo "Retry count mismatch" >&2; exit 1; }
      echo "PASS failed after $attempts attempts"
    fi
    exit 0
  fi
  if (( $(date +%s) - start >= timeout )); then
    echo "Timed out; task=$task_id status=$status" >&2
    exit 1
  fi
  sleep 5
done
