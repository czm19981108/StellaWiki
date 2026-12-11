#!/usr/bin/env bash
# Usage: bash build-and-push-images.sh REGISTRY TAG
set -euo pipefail

if [[ "$#" -ne 2 ]]; then
  echo "usage: bash $0 REGISTRY TAG" >&2
  exit 2
fi
registry="${1%/}"
tag="$2"
[[ "$registry" =~ ^[A-Za-z0-9._:/-]+$ ]] || { echo "invalid registry" >&2; exit 1; }
[[ "$tag" =~ ^[A-Za-z0-9._-]+$ ]] || { echo "invalid tag" >&2; exit 1; }

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
container_cli="${CONTAINER_CLI:-docker}"
api_image="$registry/stellawiki-api:$tag"
worker_image="$registry/stellawiki-worker:$tag"
web_image="$registry/stellawiki-web:$tag"
backend_build_args=()
web_build_args=()
[[ -n "${PIP_INDEX_URL:-}" ]] && backend_build_args+=(--build-arg PIP_INDEX_URL)
[[ -n "${PIP_TRUSTED_HOST:-}" ]] && backend_build_args+=(--build-arg PIP_TRUSTED_HOST)
[[ -n "${NPM_CONFIG_REGISTRY:-}" ]] && web_build_args+=(--build-arg NPM_CONFIG_REGISTRY)

"$container_cli" build --pull=false "${backend_build_args[@]}" -t "$api_image" "$repo_root/backend"
"$container_cli" tag "$api_image" "$worker_image"
"$container_cli" build --pull=false "${web_build_args[@]}" -t "$web_image" "$repo_root/web"

"$container_cli" push "$api_image"
"$container_cli" push "$worker_image"
"$container_cli" push "$web_image"
printf '%s\n' "$api_image" "$worker_image" "$web_image"
