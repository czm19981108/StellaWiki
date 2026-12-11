#!/usr/bin/env bash
set -euo pipefail

namespace=stellawiki

worker_pod() {
  local pod
  pod="$(kubectl -n "$namespace" get pods -l app=stellawiki-worker \
    --field-selector=status.phase=Running \
    -o jsonpath='{.items[0].metadata.name}')"
  [[ -n "$pod" ]] || { echo "No running StellaWiki Worker Pod" >&2; return 1; }
  printf '%s\n' "$pod"
}

task_json() {
  local pod="$1" task_id="$2"
  kubectl -n "$namespace" exec "$pod" -- \
    python -m stellawiki.task_status --id "$task_id" --json
}

json_field() {
  local key="$1"
  python3 -c 'import json,sys; value=json.load(sys.stdin)[sys.argv[1]]; print("" if value is None else value)' "$key"
}

submit_one() {
  local file="$1" pod="$2" remote result task_id
  [[ -f "$file" ]] || { echo "File not found: $file" >&2; return 1; }
  case "$file" in
    *.yaml|*.yml|*.csv) ;;
    *) echo "Expected .yaml, .yml or .csv" >&2; return 1 ;;
  esac
  remote="/tmp/stellawiki-m2-$(date +%s)-$$.${file##*.}"
  kubectl -n "$namespace" cp "$file" "$pod:$remote" >&2
  if ! result="$(kubectl -n "$namespace" exec "$pod" -- \
      python -m stellawiki.batch_import "$remote" --json)"; then
    kubectl -n "$namespace" exec "$pod" -- rm -f -- "$remote" >/dev/null 2>&1 || true
    return 1
  fi
  kubectl -n "$namespace" exec "$pod" -- rm -f -- "$remote" >/dev/null
  task_id="$(printf '%s' "$result" | python3 -c \
    'import json,sys; x=json.load(sys.stdin); assert x["count"]==1, "provide exactly one repository"; print(x["task_ids"][0])')"
  printf '%s\n' "$task_id"
}
