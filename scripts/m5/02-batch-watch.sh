#!/usr/bin/env bash
# Usage: bash scripts/m5/02-batch-watch.sh BATCH_JSON [TIMEOUT_SECONDS]
set -euo pipefail

[[ "$#" -ge 1 && "$#" -le 2 ]] || { echo "Usage: bash $0 BATCH_JSON [TIMEOUT_SECONDS]" >&2; exit 2; }
manifest="$1"
timeout_seconds="${2:-14400}"
[[ -f "$manifest" ]] || { echo "Batch file not found: $manifest" >&2; exit 1; }
[[ "$timeout_seconds" =~ ^[0-9]+$ && "$timeout_seconds" -gt 0 ]] || { echo "TIMEOUT_SECONDS must be positive" >&2; exit 2; }
api_url="${STELLAWIKI_API_URL:-http://12.103.47.193:30800}"
started="$(date +%s)"
response_file="$(mktemp /tmp/stellawiki-m5-tasks.XXXXXX.json)"
trap 'rm -f -- "$response_file"' EXIT

while true; do
  curl --fail --silent --show-error \
    "$api_url/api/v1/tasks?limit=500" >"$response_file"
  set +e
  python3 - "$manifest" "$response_file" <<'PY'
import collections, json, sys
manifest = json.load(open(sys.argv[1], encoding="utf-8"))
payload = json.load(open(sys.argv[2], encoding="utf-8"))
wanted = set(manifest["task_ids"])
tasks = [task for task in payload["tasks"] if task["id"] in wanted]
counts = collections.Counter(task["status"] for task in tasks)
missing = len(wanted) - len(tasks)
print(" ".join([f"{name}={counts[name]}" for name in ("queued","running","succeeded","failed")]) + f" missing={missing}")
if counts["failed"]:
    for task in tasks:
        if task["status"] == "failed":
            print(f"FAILED task={task['"'"'id'"'"']} repository={task['"'"'repository_name'"'"']} error={task.get('"'"'error_summary'"'"') or '"'"'-'"'"'}")
    raise SystemExit(2)
if len(tasks) == len(wanted) and counts["succeeded"] == len(wanted):
    raise SystemExit(0)
raise SystemExit(1)
PY
  state="$?"
  set -e
  [[ "$state" -eq 0 ]] && { echo "PASS: all batch tasks succeeded"; exit 0; }
  [[ "$state" -eq 2 ]] && exit 1
  now="$(date +%s)"
  [[ $((now - started)) -lt "$timeout_seconds" ]] || { echo "Timed out waiting for batch" >&2; exit 1; }
  sleep 30
done
