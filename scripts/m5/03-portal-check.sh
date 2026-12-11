#!/usr/bin/env bash
# Usage: bash scripts/m5/03-portal-check.sh REPOSITORY_ID EXACT_KEYWORD NATURAL_LANGUAGE_QUERY
set -euo pipefail

[[ "$#" -eq 3 && "$1" =~ ^[0-9]+$ ]] || {
  echo "Usage: bash $0 REPOSITORY_ID EXACT_KEYWORD NATURAL_LANGUAGE_QUERY" >&2; exit 2;
}
repository_id="$1"
keyword="$2"
question="$3"
api_url="${STELLAWIKI_API_URL:-http://12.103.47.193:30800}"
web_url="${STELLAWIKI_WEB_URL:-http://12.103.47.193:30080}"

curl --fail --silent --show-error "$web_url/" | grep -q 'StellaWiki'
repositories="$(curl --fail --silent --show-error "$api_url/api/v1/repositories")"
detail="$(curl --fail --silent --show-error "$api_url/api/v1/repositories/$repository_id")"
tasks="$(curl --fail --silent --show-error "$api_url/api/v1/tasks?limit=100")"
models="$(curl --fail --silent --show-error "$api_url/api/v1/model-calls?limit=100")"
search="$(curl --fail --silent --show-error --get "$api_url/api/v1/search" \
  --data-urlencode "q=$question" --data-urlencode 'mode=hybrid' \
  --data-urlencode "repository_id=$repository_id" --data-urlencode 'limit=5')"

response_dir="$(mktemp -d /tmp/stellawiki-m5-portal.XXXXXX)"
trap 'rm -rf -- "$response_dir"' EXIT
printf '%s' "$repositories" >"$response_dir/repositories.json"
printf '%s' "$detail" >"$response_dir/detail.json"
printf '%s' "$tasks" >"$response_dir/tasks.json"
printf '%s' "$models" >"$response_dir/models.json"
printf '%s' "$search" >"$response_dir/search.json"

python3 - "$repository_id" "$keyword" "$response_dir" <<'PY'
import json, sys
repository_id = int(sys.argv[1])
keyword = sys.argv[2].lower()
response_dir = sys.argv[3]
def read(name):
    with open(f"{response_dir}/{name}.json", encoding="utf-8") as handle:
        return json.load(handle)
repositories = read("repositories")
detail = read("detail")
tasks = read("tasks")
models = read("models")
search = read("search")
assert any(item["id"] == repository_id for item in repositories["repositories"])
assert detail["id"] == repository_id and detail["snapshot_id"]
kinds = {item["kind"] for item in detail["documents"]}
for required in ("repository-summary", "module-summary", "http-endpoint", "sql", "relation"):
    assert required in kinds, f"repository lacks {required} documents"
assert any(keyword in (item["title"] + " " + item["content"]).lower() for item in detail["documents"]), "exact keyword absent from published documents"
assert tasks["count"] > 0, "task API returned no rows"
assert "totals" in models and "groups" in models and "recent" in models
assert search["count"] > 0, "hybrid search returned no result"
print("PASS portal repositories=%s documents=%s tasks=%s model_calls=%s search=%s" % (
    repositories["count"], len(detail["documents"]), tasks["count"],
    models["totals"].get("calls", 0), search["count"]))
PY
