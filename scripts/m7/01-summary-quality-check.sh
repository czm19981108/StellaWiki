#!/usr/bin/env bash
# Usage: bash scripts/m7/01-summary-quality-check.sh TASK_ID
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/../m2/common.sh"

[[ "$#" -eq 1 && "$1" =~ ^[0-9]+$ ]] || {
  echo "Usage: bash $0 TASK_ID" >&2; exit 2;
}
pod="$(worker_pod)"
data="$(kubectl -n "$namespace" exec "$pod" -- \
  python -m stellawiki.summary_quality_report --id "$1" --json)"
printf '%s\n' "$data" | python3 -m json.tool
printf '%s' "$data" | python3 -c '
import json, re, sys
x = json.load(sys.stdin)
assert x["status"] == "succeeded", x
assert x["parser_version"] == "m7-v2", x
assert re.fullmatch(r"[0-9a-f]{40}", x["commit_id"] or ""), x
assert x["module_summaries"] > 0, x
assert x["max_module_summary_chars"] > 0, x
assert x["truncated_calls"] == 0, x
assert x["finish_length_calls"] == 0, x
if x["chat_calls"] > 0:
    assert x["module_summary_max_tokens"] >= 2400, x
    assert x["summary_part_calls"] == 0, x
    assert x["summary_reduce_calls"] == 0, x
print("PASS task=%s mode=%s modules=%s max_chars=%s chat_calls=%s parts=%s reduces=%s truncated=0" % (
    x["task_id"], x["scan_mode"], x["module_summaries"],
    x["max_module_summary_chars"], x["chat_calls"], x["summary_part_calls"],
    x["summary_reduce_calls"]))
'
