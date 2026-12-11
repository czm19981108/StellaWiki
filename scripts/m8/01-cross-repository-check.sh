#!/usr/bin/env bash
set -euo pipefail

if [[ "$#" -ne 3 ]]; then
  echo "usage: bash $0 CALLER_TASK_ID PROVIDER_TASK_ID PROTOCOL" >&2
  echo "PROTOCOL: dubbo | http | kafka | rocketmq" >&2
  exit 2
fi

caller_task_id="$1"
provider_task_id="$2"
protocol="$3"
[[ "$caller_task_id" =~ ^[0-9]+$ && "$provider_task_id" =~ ^[0-9]+$ ]] || {
  echo "task IDs must be positive integers" >&2
  exit 2
}
[[ "$protocol" =~ ^(dubbo|http|kafka|rocketmq)$ ]] || {
  echo "invalid protocol: $protocol" >&2
  exit 2
}

pod_name="$(kubectl -n stellawiki get pod \
  -l app=stellawiki-worker \
  --field-selector=status.phase=Running \
  -o jsonpath='{.items[0].metadata.name}')"
[[ -n "$pod_name" ]] || { echo "running Worker Pod not found" >&2; exit 1; }

kubectl -n stellawiki exec "$pod_name" -- \
  python -m stellawiki.cross_repository_report \
  --caller-task "$caller_task_id" \
  --provider-task "$provider_task_id" \
  --protocol "$protocol"
