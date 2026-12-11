#!/usr/bin/env bash
# retry ONE_DENIED_REPO.yaml | lease RUNNING_TASK_ID --apply
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

if [[ "$#" -eq 2 && "$1" == retry ]]; then
  bash "$(dirname "${BASH_SOURCE[0]}")/01-small-repo.sh" "$2" failed
  exit
fi
[[ "$#" -ge 2 && "$#" -le 3 && "$1" == lease && "$2" =~ ^[0-9]+$ ]] || {
  echo "Usage: bash $0 retry ONE_DENIED_REPO.yaml" >&2
  echo "   or: bash $0 lease RUNNING_TASK_ID [--apply]" >&2
  exit 2
}

task_id="$2"
pod="$(worker_pod)"
data="$(task_json "$pod" "$task_id")"
status="$(printf '%s' "$data" | json_field status)"
attempts="$(printf '%s' "$data" | json_field attempts)"
maximum="$(printf '%s' "$data" | json_field max_attempts)"
count="$(kubectl -n "$namespace" exec "$pod" -- \
  python -m stellawiki.task_status --running-count)"
[[ "$status" == running && "$count" == 1 && "$attempts" -lt "$maximum" ]] || {
  echo "Requires exactly one running task with a remaining retry" >&2; exit 1;
}
echo "context=$(kubectl config current-context) task=$task_id pod=$pod attempt=$attempts"
if [[ "${3:-}" != --apply ]]; then
  echo "DRY RUN: set M2_TEST_CONTEXT and add --apply to interrupt this test Worker Pod"
  exit 0
fi
context="$(kubectl config current-context)"
[[ -n "${M2_TEST_CONTEXT:-}" && "$M2_TEST_CONTEXT" == "$context" ]] || {
  echo "M2_TEST_CONTEXT must equal the current test-cluster context" >&2; exit 1;
}

# Recheck immediately before interrupting the specific Pod.
data="$(task_json "$pod" "$task_id")"
[[ "$(printf '%s' "$data" | json_field status)" == running ]] || {
  echo "Task stopped running; no Pod was deleted" >&2; exit 1;
}
kubectl -n "$namespace" delete pod "$pod" --wait=false >/dev/null
echo "Interrupted test Worker Pod; waiting for a replacement and lease recovery"
start="$(date +%s)"
while true; do
  replacement="$(worker_pod 2>/dev/null || true)"
  if [[ -n "$replacement" && "$replacement" != "$pod" ]]; then
    data="$(task_json "$replacement" "$task_id" 2>/dev/null || true)"
    if [[ -n "$data" ]]; then
      new_attempts="$(printf '%s' "$data" | json_field attempts)"
      status="$(printf '%s' "$data" | json_field status)"
      if (( new_attempts > attempts )); then
        echo "PASS task=$task_id status=$status attempts=$new_attempts"
        exit 0
      fi
    fi
  fi
  if (( $(date +%s) - start >= 420 )); then
    echo "Lease recovery not observed within 420 seconds" >&2; exit 1
  fi
  sleep 5
done
