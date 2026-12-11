#!/usr/bin/env bash
# Run on .192 after a representative Java repository scan succeeds.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/../m2/common.sh"

[[ "$#" -ge 1 && "$#" -le 2 && "$1" =~ ^[0-9]+$ ]] || {
  echo "Usage: bash $0 TASK_ID [annotations|xml|any]" >&2; exit 2;
}
expected="${2:-any}"
[[ "$expected" == annotations || "$expected" == xml || "$expected" == any ]] || {
  echo "Expected source type: annotations, xml or any" >&2; exit 2;
}
pod="$(worker_pod)"
data="$(kubectl -n "$namespace" exec "$pod" -- \
  python -m stellawiki.java_report --id "$1" --json)"
printf '%s' "$data" | python3 -c '
import json, re, sys
x = json.load(sys.stdin)
expected = sys.argv[1]
assert x["status"] == "succeeded", "task has not succeeded"
assert re.fullmatch(r"[0-9a-f]{40}", x["commit_id"] or ""), "invalid commit"
counts = x["counts"]
for key in ("components", "endpoints", "relations", "sql_statements"):
    assert counts[key] > 0, f"no {key} extracted"
for group in ("components", "endpoints", "relations", "sql_statements"):
    for item in x["java_analysis"][group]:
        evidence = item.get("evidence") or {}
        assert evidence.get("path"), f"{group} item lacks evidence path"
        assert (evidence.get("line_start") or 0) > 0, f"{group} item lacks source line"
sql_paths = [item["evidence"]["path"] for item in x["java_analysis"]["sql_statements"]]
if expected == "annotations":
    assert any(path.endswith(".java") for path in sql_paths), "no annotation SQL evidence"
elif expected == "xml":
    assert any(path.endswith(".xml") for path in sql_paths), "no Mapper XML SQL evidence"
print("PASS task=%s components=%s endpoints=%s relations=%s sql_statements=%s warnings=%s" % (
    x["task_id"], counts["components"], counts["endpoints"], counts["relations"],
    counts["sql_statements"], counts["warnings"]))
' "$expected"
