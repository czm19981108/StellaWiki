#!/usr/bin/env bash
# Usage: bash scripts/m4/01-snapshot-check.sh TASK_ID
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/../m2/common.sh"

[[ "$#" -eq 1 && "$1" =~ ^[0-9]+$ ]] || {
  echo "Usage: bash $0 TASK_ID" >&2; exit 2;
}
pod="$(worker_pod)"
data="$(kubectl -n "$namespace" exec "$pod" -- \
  python -m stellawiki.snapshot_report "$1" --json)"
printf '%s' "$data" | python3 -c '
import json, re, sys
x = json.load(sys.stdin)
assert x["task_status"] == "succeeded", "task has not succeeded"
assert re.fullmatch(r"[0-9a-f]{40}", x["commit_id"] or ""), "invalid commit"
assert x["snapshot_status"] == "published", "snapshot is not published"
assert x["parser_version"] == "m4-v1", "unexpected parser version"
assert re.fullmatch(r"[0-9a-f]{64}", x["checksum"] or ""), "invalid checksum"
assert x["embedding_dimensions"] == 1024, "unexpected embedding dimensions"
assert x["document_count"] > 0, "snapshot contains no documents"
assert x["document_count"] == x["stored_document_count"], "document count mismatch"
print("PASS task=%s snapshot=%s documents=%s checksum=%s models=%s/%s" % (
    x["task_id"], x["snapshot_id"], x["document_count"], x["checksum"],
    x["generator_model"], x["embedding_model"]))
'
