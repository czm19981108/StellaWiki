#!/usr/bin/env bash
# Usage: bash deploy-stellawiki.sh --apply IMAGE_PREFIX TAG SECRET_ENV MANIFEST
set -euo pipefail

if [[ "${1:-}" != "--apply" || "$#" -ne 5 ]]; then
  echo "usage: bash $0 --apply IMAGE_PREFIX TAG SECRET_ENV MANIFEST" >&2
  exit 2
fi
if [[ "$(id -u)" -ne 0 ]] || ! ip -4 address show | grep -qw 12.103.47.192; then
  echo "run as root on 12.103.47.192" >&2
  exit 1
fi

image_prefix="${2%/}"
tag="$3"
secret_env="$4"
manifest="$5"
model_env="$(dirname -- "$secret_env")/stellawiki-model.env"
[[ "$image_prefix" =~ ^[A-Za-z0-9._:/-]+$ ]] || { echo "invalid image prefix" >&2; exit 1; }
[[ "$tag" =~ ^[A-Za-z0-9._-]+$ ]] || { echo "invalid tag" >&2; exit 1; }
[[ -s "$secret_env" && -s "$model_env" && -s "$manifest" ]] || {
  echo "secret env, persistent stellawiki-model.env, and manifest are required" >&2
  exit 1
}
while IFS= read -r line || [[ -n "$line" ]]; do
  line="${line%$'\r'}"
  [[ -z "$line" || "$line" == \#* ]] && continue
  key="${line%%=*}"
  case "$key" in
    CHAT_BASE_URL|CHAT_MODEL|EMBEDDING_BASE_URL|EMBEDDING_MODEL|EMBEDDING_DIMENSIONS|\
    EMBEDDING_BATCH_SIZE|CHAT_STREAM_INCLUDE_USAGE|MODEL_REQUEST_TIMEOUT_SECONDS|MODEL_REQUEST_MAX_ATTEMPTS|\
    MODEL_RETRY_BACKOFF_SECONDS|SUMMARY_MAX_TOKENS|MODULE_SUMMARY_MAX_TOKENS|\
    REPOSITORY_SUMMARY_MAX_TOKENS|SUMMARY_INPUT_MAX_CHARS|WIKI_PLAN_MAX_TOKENS|\
    WIKI_PAGE_MAX_TOKENS|BUSINESS_PAGE_MAX_TOKENS|BUSINESS_MODEL_DETAIL_PAGE_LIMIT|BUSINESS_WIKI_PAGE_LIMIT|\
    WIKI_PAGE_INPUT_MAX_CHARS) ;;
    *) echo "unexpected key in $model_env: $key" >&2; exit 1 ;;
  esac
done < "$model_env"

env_value() {
  local file="$1" key="$2"
  sed -n "s/^${key}=//p" "$file" | tail -n 1 | tr -d '\r'
}
postgres_password="$(env_value "$secret_env" POSTGRES_PASSWORD)"
rabbitmq_password="$(env_value "$secret_env" RABBITMQ_PASSWORD)"
legacy_model_api_key="$(env_value "$secret_env" MODEL_API_KEY)"
chat_api_key="$(env_value "$secret_env" CHAT_API_KEY)"
embedding_api_key="$(env_value "$secret_env" EMBEDDING_API_KEY)"
chat_api_key="${chat_api_key:-$legacy_model_api_key}"
embedding_api_key="${embedding_api_key:-$legacy_model_api_key}"
registry_server="$(env_value "$secret_env" REGISTRY_SERVER)"
registry_username="$(env_value "$secret_env" REGISTRY_USERNAME)"
registry_password="$(env_value "$secret_env" REGISTRY_PASSWORD)"
for value_name in postgres_password rabbitmq_password chat_api_key embedding_api_key; do
  [[ -n "${!value_name}" ]] || { echo "missing $value_name" >&2; exit 1; }
done
for key in CHAT_BASE_URL CHAT_MODEL EMBEDDING_BASE_URL EMBEDDING_MODEL EMBEDDING_DIMENSIONS; do
  [[ -n "$(env_value "$model_env" "$key")" ]] || {
    echo "missing $key in $model_env" >&2; exit 1
  }
done
for key in CHAT_BASE_URL EMBEDDING_BASE_URL; do
  value="$(env_value "$model_env" "$key")"
  [[ "$value" =~ ^https?://[^[:space:]]+$ && "$value" != */chat/completions && "$value" != */embeddings ]] || {
    echo "invalid $key in $model_env: expected an http(s) API base URL" >&2; exit 1
  }
done
dimensions="$(env_value "$model_env" EMBEDDING_DIMENSIONS)"
[[ "$dimensions" =~ ^[1-9][0-9]*$ ]] || {
  echo "EMBEDDING_DIMENSIONS must be a positive integer" >&2; exit 1
}

api_image="$image_prefix/stellawiki-api:$tag"
worker_image="$image_prefix/stellawiki-worker:$tag"
web_image="$image_prefix/stellawiki-web:$tag"
rendered="$(mktemp /tmp/stellawiki-app.XXXXXX.yaml)"
app_secrets="$(mktemp /tmp/stellawiki-secrets.XXXXXX.env)"
app_config="$(mktemp /tmp/stellawiki-config.XXXXXX.env)"
chmod 0600 "$app_secrets" "$app_config"
trap 'rm -f "$rendered" "$app_secrets" "$app_config"' EXIT
printf 'POSTGRES_PASSWORD=%s\nRABBITMQ_PASSWORD=%s\nMODEL_API_KEY=%s\nCHAT_API_KEY=%s\nEMBEDDING_API_KEY=%s\n' \
  "$postgres_password" "$rabbitmq_password" "$chat_api_key" \
  "$chat_api_key" "$embedding_api_key" > "$app_secrets"
cat "$model_env" > "$app_config"
printf '\n' >> "$app_config"
printf 'POSTGRES_HOST=12.103.47.194\nPOSTGRES_PORT=5432\nPOSTGRES_DB=stellawiki\nPOSTGRES_USER=stellawiki\nRABBITMQ_HOST=12.103.47.194\nRABBITMQ_PORT=5672\nRABBITMQ_USER=stellawiki\nWIKI_PAGE_MINIMUM=4\nWIKI_PAGE_LIMIT=12\nSCAN_HEARTBEAT_SECONDS=30\nSCAN_HEARTBEAT_RETRY_SECONDS=5\nSCAN_LEASE_SECONDS=300\nSTELLAWIKI_API_INTERNAL_URL=http://stellawiki-api.stellawiki.svc.cluster.local:8000\n' >> "$app_config"
sed \
  -e "s|__API_IMAGE__|$api_image|g" \
  -e "s|__WORKER_IMAGE__|$worker_image|g" \
  -e "s|__WEB_IMAGE__|$web_image|g" \
  "$manifest" > "$rendered"

kubectl create namespace stellawiki --dry-run=client -o yaml | kubectl apply -f -
kubectl label node stellawiki-k8s-wk01 stellawiki.io/workload=true --overwrite
kubectl -n stellawiki create configmap stellawiki-config \
  --from-env-file="$app_config" \
  --dry-run=client -o yaml | kubectl apply -f -
kubectl -n stellawiki create secret generic stellawiki-secrets \
  --from-env-file="$app_secrets" \
  --dry-run=client -o yaml | kubectl apply -f -

if [[ -n "$registry_server" || -n "$registry_username" || -n "$registry_password" ]]; then
  [[ -n "$registry_server" && -n "$registry_username" && -n "$registry_password" ]] || {
    echo "registry credentials must be all set or all empty" >&2; exit 1;
  }
  kubectl -n stellawiki create secret docker-registry stellawiki-registry \
    --docker-server="$registry_server" \
    --docker-username="$registry_username" \
    --docker-password="$registry_password" \
    --dry-run=client -o yaml | kubectl apply -f -
  kubectl -n stellawiki patch serviceaccount default --type merge \
    -p '{"imagePullSecrets":[{"name":"stellawiki-registry"}]}'
fi

kubectl apply -f "$rendered"
kubectl -n stellawiki rollout status deployment/stellawiki-api --timeout=300s
kubectl -n stellawiki rollout status deployment/stellawiki-worker --timeout=300s
kubectl -n stellawiki rollout status deployment/stellawiki-web --timeout=300s
kubectl -n stellawiki get pods -o wide

web_pod="$(kubectl -n stellawiki get pod -l app=stellawiki-web \
  --field-selector=status.phase=Running \
  -o jsonpath='{.items[0].metadata.name}')"
if ! kubectl -n stellawiki exec "$web_pod" -- node -e \
  "require('node:dns').lookup('stellawiki-api.stellawiki.svc.cluster.local',(e,a)=>{if(e){console.error(e);process.exit(1)};console.log(a)})"; then
  echo "Kubernetes Service DNS validation failed." >&2
  echo "Run repair-cluster-dns-node.sh on every node, then repair-cluster-dns-control-plane.sh on .192." >&2
  exit 1
fi

if command -v curl >/dev/null 2>&1; then
  curl --fail --silent --show-error http://12.103.47.193:30800/ready
  echo
  curl --fail --silent --show-error http://12.103.47.193:30080/ >/dev/null
  echo "web: ok"
fi
