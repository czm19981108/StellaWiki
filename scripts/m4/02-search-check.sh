#!/usr/bin/env bash
# Usage: bash scripts/m4/02-search-check.sh KEYWORD_QUERY [REPOSITORY_ID] [SEMANTIC_QUERY]
set -euo pipefail

[[ "$#" -ge 1 && "$#" -le 3 && -n "$1" ]] || {
  echo "Usage: bash $0 KEYWORD_QUERY [REPOSITORY_ID] [SEMANTIC_QUERY]" >&2; exit 2;
}
keyword_query="$1"
repository_id="${2:-}"
semantic_query="${3:-$keyword_query}"
[[ -z "$repository_id" || "$repository_id" =~ ^[0-9]+$ ]] || {
  echo "REPOSITORY_ID must be numeric" >&2; exit 2;
}
api_url="${STELLAWIKI_API_URL:-http://12.103.47.193:30800}"

for mode in keyword semantic hybrid; do
  query="$keyword_query"
  [[ "$mode" == semantic || "$mode" == hybrid ]] && query="$semantic_query"
  args=(--fail --silent --show-error --get "$api_url/api/v1/search"
        --data-urlencode "q=$query" --data-urlencode "mode=$mode"
        --data-urlencode "limit=10")
  [[ -n "$repository_id" ]] && args+=(--data-urlencode "repository_id=$repository_id")
  data="$(curl "${args[@]}")"
  printf '%s' "$data" | python3 -c '
import json, sys
x = json.load(sys.stdin)
expected = sys.argv[1]
assert x["mode"] == expected, "unexpected search mode"
assert x["count"] > 0, f"{expected} returned no result"
for item in x["results"]:
    assert item["snapshot_id"] and item["checksum"], "result lacks published snapshot"
    assert item["title"] and item["content"], "result lacks document content"
print("PASS mode=%s query=%s count=%s first=%s" % (
    expected, x["query"], x["count"], x["results"][0]["title"]))
' "$mode"
done
