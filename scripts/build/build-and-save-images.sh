#!/usr/bin/env bash
# Run on an internet-connected amd64 build machine with Docker.
# Usage: bash build-and-save-images.sh TAG OUTPUT_ARCHIVE
set -euo pipefail

if [[ "$#" -ne 2 ]]; then
  echo "usage: bash $0 TAG OUTPUT_ARCHIVE(.tar or .tar.gz)" >&2
  exit 2
fi
tag="$1"
output="$2"
[[ "$tag" =~ ^[A-Za-z0-9._-]+$ ]] || { echo "invalid tag" >&2; exit 1; }
[[ "$output" == *.tar || "$output" == *.tar.gz ]] || {
  echo "OUTPUT_ARCHIVE must end with .tar or .tar.gz" >&2
  exit 1
}

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
container_cli="${CONTAINER_CLI:-docker}"
api_image="stellawiki/stellawiki-api:$tag"
worker_image="stellawiki/stellawiki-worker:$tag"
web_image="stellawiki/stellawiki-web:$tag"
backend_build_args=()
web_build_args=()
[[ -n "${PIP_INDEX_URL:-}" ]] && backend_build_args+=(--build-arg PIP_INDEX_URL)
[[ -n "${PIP_TRUSTED_HOST:-}" ]] && backend_build_args+=(--build-arg PIP_TRUSTED_HOST)
if [[ -n "${BACKEND_BASE_IMAGE:-}" ]]; then
  backend_build_args+=(--build-arg "BACKEND_BASE_IMAGE=$BACKEND_BASE_IMAGE")
  backend_build_args+=(--build-arg INSTALL_RUNTIME_DEPS=false)
fi
[[ -n "${NPM_CONFIG_REGISTRY:-}" ]] && web_build_args+=(--build-arg NPM_CONFIG_REGISTRY)

"$container_cli" build --platform linux/amd64 "${backend_build_args[@]}" \
  -t "$api_image" "$repo_root/backend"
"$container_cli" tag "$api_image" "$worker_image"
if [[ -n "${WEB_BASE_IMAGE:-}" ]]; then
  "$container_cli" tag "$WEB_BASE_IMAGE" "$web_image"
else
  "$container_cli" build --platform linux/amd64 "${web_build_args[@]}" \
    -t "$web_image" "$repo_root/web"
fi
if [[ "$output" == *.tar.gz ]]; then
  command -v gzip >/dev/null 2>&1 || {
    echo "gzip is required for .tar.gz output" >&2
    exit 1
  }
  "$container_cli" image save "$api_image" "$worker_image" "$web_image" | gzip -6 > "$output"
else
  "$container_cli" image save -o "$output" "$api_image" "$worker_image" "$web_image"
fi

output_dir="$(cd -- "$(dirname -- "$output")" && pwd)"
output_name="$(basename -- "$output")"
(cd "$output_dir" && sha256sum "$output_name" > "$output_name.sha256")
printf '%s\n' "$api_image" "$worker_image" "$web_image"
echo "archive: $output"
echo "checksum: $output.sha256"
