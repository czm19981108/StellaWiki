#!/usr/bin/env bash
# Usage: bash scripts/m5/01-batch-submit.sh REPOSITORIES_YAML_OR_CSV BATCH_JSON
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/../m2/common.sh"

[[ "$#" -eq 2 ]] || { echo "Usage: bash $0 REPOSITORIES_YAML_OR_CSV BATCH_JSON" >&2; exit 2; }
input="$1"
output="$2"
[[ -f "$input" ]] || { echo "Repository file not found: $input" >&2; exit 1; }
[[ "$output" == *.json ]] || { echo "BATCH_JSON must end with .json" >&2; exit 2; }
[[ -d "$(dirname -- "$output")" ]] || { echo "Output directory does not exist" >&2; exit 1; }

pod="$(worker_pod)"
remote="/tmp/stellawiki-m5-batch-$(date +%s)-$$.${input##*.}"
temporary="$(mktemp "${output}.tmp.XXXXXX")"
trap 'kubectl -n "$namespace" exec "$pod" -- rm -f -- "$remote" >/dev/null 2>&1 || true; rm -f -- "$temporary"' EXIT
kubectl -n "$namespace" cp "$input" "$pod:$remote"
kubectl -n "$namespace" exec "$pod" -- \
  python -m stellawiki.batch_import "$remote" --json >"$temporary"
python3 - "$temporary" <<'PY'
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
count = data.get("count", 0)
assert 1 <= count <= 40, "one batch must contain between 1 and 40 repositories"
assert len(data.get("task_ids", [])) == count, "task count mismatch"
assert len(set(data["task_ids"])) == count, "batch contains duplicate active tasks"
PY
chmod 0600 "$temporary"
mv -f -- "$temporary" "$output"
kubectl -n "$namespace" exec "$pod" -- rm -f -- "$remote" >/dev/null
trap - EXIT
echo "submitted batch: $output"
python3 -c 'import json,sys; x=json.load(open(sys.argv[1])); print("count=%s task_ids=%s" % (x["count"], ",".join(map(str,x["task_ids"]))))' "$output"
