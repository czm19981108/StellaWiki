#!/usr/bin/env bash
# Usage: bash push-stellawiki-images.sh --apply REGISTRY_ENV TAG
set -euo pipefail

if [[ "${1:-}" != "--apply" || "$#" -ne 3 ]]; then
  echo "usage: bash $0 --apply REGISTRY_ENV TAG" >&2
  exit 2
fi
if [[ "$(id -u)" -ne 0 ]] || ! ip -4 address show | grep -qw 12.103.47.193; then
  echo "run as root on 12.103.47.193" >&2
  exit 1
fi

env_file="$2"
tag="$3"
[[ -f "$env_file" ]] || { echo "missing registry env: $env_file" >&2; exit 1; }
[[ "$tag" =~ ^[A-Za-z0-9._-]+$ ]] || { echo "invalid tag" >&2; exit 1; }

env_value() {
  local key="$1"
  sed -n "s/^${key}=//p" "$env_file" | tail -n 1 | tr -d '\r'
}
registry="$(env_value REGISTRY_SERVER)"
project="$(env_value REGISTRY_PROJECT)"
username="$(env_value REGISTRY_USERNAME)"
password="$(env_value REGISTRY_PASSWORD)"
insecure="$(env_value REGISTRY_INSECURE)"
[[ "$registry" =~ ^[A-Za-z0-9.-]+(:[0-9]+)?$ ]] || { echo "REGISTRY_SERVER must be host[:port] without a URL scheme" >&2; exit 1; }
[[ "$project" =~ ^[A-Za-z0-9._/-]+$ && "$project" != /* && "$project" != */ ]] || { echo "invalid REGISTRY_PROJECT" >&2; exit 1; }
[[ -n "$username" && -n "$password" ]] || { echo "registry credentials are required" >&2; exit 1; }
[[ "$insecure" == "true" || "$insecure" == "false" ]] || { echo "REGISTRY_INSECURE must be true or false" >&2; exit 1; }

if [[ "$insecure" == "true" && "$registry" != *:* ]]; then
  registry="${registry}:80"
  echo "using plain HTTP registry: $registry"
fi

nerdctl_args=(--namespace k8s.io)
[[ "$insecure" == "true" ]] && nerdctl_args+=(--insecure-registry)
auth_dir="$(mktemp -d /tmp/stellawiki-registry-auth.XXXXXX)"
chmod 0700 "$auth_dir"
export DOCKER_CONFIG="$auth_dir"
trap 'rm -f "$auth_dir/config.json"; rmdir "$auth_dir" 2>/dev/null || true' EXIT
printf '%s' "$password" | nerdctl "${nerdctl_args[@]}" login \
  --username "$username" --password-stdin "$registry"

for name in stellawiki-api stellawiki-worker stellawiki-web; do
  source_image="docker.io/stellawiki/$name:$tag"
  target_image="$registry/$project/$name:$tag"
  nerdctl "${nerdctl_args[@]}" image inspect "$source_image" >/dev/null 2>&1 || {
    echo "source image not found in k8s.io: $source_image" >&2
    exit 1
  }
  nerdctl "${nerdctl_args[@]}" tag "$source_image" "$target_image"
  nerdctl "${nerdctl_args[@]}" push "$target_image"
  echo "pushed: $target_image"
done

echo "deployment image prefix: $registry/$project"
