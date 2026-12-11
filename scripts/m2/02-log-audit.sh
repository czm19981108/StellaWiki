#!/usr/bin/env bash
# Run on .192: bash scripts/m2/02-log-audit.sh TASK_ID
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

[[ "$#" -eq 1 && "$1" =~ ^[0-9]+$ ]] || {
  echo "Usage: bash $0 TASK_ID" >&2; exit 2;
}
pod="$(worker_pod)"
data="$(task_json "$pod" "$1")"
status="$(printf '%s' "$data" | json_field status)"
error="$(printf '%s' "$data" | json_field error_summary)"
logs="$(kubectl -n "$namespace" logs deployment/stellawiki-worker --tail=80)"

if printf '%s\n%s\n' "$logs" "$error" | grep -Eiq \
  'BEGIN [A-Z ]*PRIVATE KEY|POSTGRES_PASSWORD[=:]|RABBITMQ_PASSWORD[=:]|Authorization:[[:space:]]*Bearer|token[=:]'; then
  echo "FAIL: possible credential in Worker logs; inspect securely, do not photograph logs" >&2
  exit 1
fi
echo "task=$1 status=$status"
echo "error_summary=${error:--}"
echo "PASS: no common credential pattern in last 80 Worker log lines"
echo "Manual review is still required; this is not a proof of absence."
