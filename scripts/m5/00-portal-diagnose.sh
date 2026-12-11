#!/usr/bin/env bash
# Read-only diagnosis for M5 portal HTTP 500 errors. Run on the control node.
set -u

namespace=stellawiki
api_node_url="${STELLAWIKI_API_URL:-http://12.103.47.193:30800}"
web_node_url="${STELLAWIKI_WEB_URL:-http://12.103.47.193:30080}"

command -v kubectl >/dev/null || { echo "kubectl is required" >&2; exit 1; }
command -v curl >/dev/null || { echo "curl is required" >&2; exit 1; }

api_pod="$(kubectl -n "$namespace" get pod -l app=stellawiki-api \
  --field-selector=status.phase=Running \
  -o jsonpath='{.items[0].metadata.name}')"
web_pod="$(kubectl -n "$namespace" get pod -l app=stellawiki-web \
  --field-selector=status.phase=Running \
  -o jsonpath='{.items[0].metadata.name}')"
[[ -n "$api_pod" && -n "$web_pod" ]] || {
  echo "Running API or Web Pod was not found" >&2
  exit 1
}

probe() {
  local label="$1" url="$2" code
  code="$(curl --noproxy '*' --silent --show-error \
    --output /dev/null --write-out '%{http_code}' "$url" 2>&1)"
  printf '%-34s %s\n' "$label" "$code"
}

echo "== NodePort HTTP status =="
probe "api /ready" "$api_node_url/ready"
probe "api repositories" "$api_node_url/api/v1/repositories"
probe "api tasks" "$api_node_url/api/v1/tasks?limit=5"
probe "api model-calls" "$api_node_url/api/v1/model-calls?limit=5"
probe "web home" "$web_node_url/"
probe "web proxy repositories" "$web_node_url/backend/v1/repositories"
probe "web proxy tasks" "$web_node_url/backend/v1/tasks?limit=5"
probe "web proxy model-calls" "$web_node_url/backend/v1/model-calls?limit=5"

echo
echo "== Web Pod to API Service =="
kubectl -n "$namespace" exec -i "$web_pod" -- node - <<'JS'
void (async () => {
const urls = [
  "http://stellawiki-api:8000/ready",
  "http://12.103.47.193:30800/ready",
  "http://stellawiki-api:8000/api/v1/repositories",
  "http://stellawiki-api:8000/api/v1/tasks?limit=5",
  "http://stellawiki-api:8000/api/v1/model-calls?limit=5",
];
for (const url of urls) {
  try {
    const response = await fetch(url);
    console.log(response.status, url);
  } catch (error) {
    console.log("FETCH_FAILED", url, error.cause?.code || error.name);
  }
}
})();
JS

echo
echo "== Portal queries inside API Pod =="
kubectl -n "$namespace" exec -i "$api_pod" -- python - <<'PY'
import asyncio
import traceback

from stellawiki.portal_store import list_repositories, list_tasks, model_call_report
from stellawiki.scan_store import connect_postgres

async def main():
    database = await connect_postgres()
    checks = (
        ("repositories", lambda: list_repositories(database)),
        ("tasks", lambda: list_tasks(database, 5)),
        ("model-calls", lambda: model_call_report(database, 5)),
    )
    try:
        for name, call in checks:
            try:
                value = await call()
                count = len(value) if isinstance(value, list) else value["totals"]["calls"]
                print(f"PASS {name} count={count}")
            except Exception as error:
                print(f"FAIL {name}: {type(error).__name__}: {error}")
                traceback.print_exc(limit=4)
    finally:
        await database.close()

asyncio.run(main())
PY

echo
echo "== Recent API log =="
kubectl -n "$namespace" logs "$api_pod" --tail=120

echo
echo "== Recent Web log =="
kubectl -n "$namespace" logs "$web_pod" --tail=80
