#!/usr/bin/env bash
# Usage: bash scripts/build/package-source.sh VERSION [OUTPUT_TAR_GZ]
set -euo pipefail

if [[ "$#" -lt 1 || "$#" -gt 2 ]]; then
  echo "usage: bash $0 VERSION [OUTPUT_TAR_GZ]" >&2
  exit 2
fi

version="$1"
[[ "$version" =~ ^[A-Za-z0-9._-]+$ ]] || {
  echo "invalid version: $version" >&2
  exit 2
}

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
repo_parent="$(dirname -- "$repo_root")"
repo_name="$(basename -- "$repo_root")"
output="${2:-$repo_root/stellawiki-source-$version.tar.gz}"
[[ "$output" == *.tar.gz ]] || {
  echo "OUTPUT_TAR_GZ must end with .tar.gz" >&2
  exit 2
}
output="$(cd -- "$(dirname -- "$output")" && pwd)/$(basename -- "$output")"
temporary="$(mktemp "${output}.tmp.XXXXXX")"
trap 'rm -f -- "$temporary"' EXIT

tar -C "$repo_parent" -czf "$temporary" \
  --exclude="$repo_name/.git" \
  --exclude="$repo_name/.idea" \
  --exclude="$repo_name/.vscode" \
  --exclude="$repo_name/web/node_modules" \
  --exclude="$repo_name/web/.next" \
  --exclude="$repo_name/backend/.venv" \
  --exclude="$repo_name/test-projects" \
  --exclude='*/.pytest_cache' \
  --exclude="$repo_name/.tar.gz" \
  --exclude='*/__pycache__' \
  --exclude='*.pyc' \
  --exclude='*.log' \
  --exclude="$repo_name/stellawiki-app-images-*.tar" \
  --exclude="$repo_name/stellawiki-app-images-*.tar.sha256" \
  --exclude="$repo_name/stellawiki-app-images-*.tar.gz" \
  --exclude="$repo_name/stellawiki-app-images-*.tar.gz.sha256" \
  --exclude="$repo_name/stellawiki-source-*.tar.gz" \
  --exclude="$repo_name/stellawiki-source-*.tar.gz.sha256" \
  --exclude="$repo_name/stellawiki-source-*.tar.gz.tmp.*" \
  --exclude='*/stellawiki-app-images-*.tar' \
  --exclude='*/stellawiki-app-images-*.tar.sha256' \
  --exclude='*/stellawiki-app-images-*.tar.gz' \
  --exclude='*/stellawiki-app-images-*.tar.gz.sha256' \
  --exclude='*/stellawiki-source-*.tar.gz' \
  --exclude='*/stellawiki-source-*.tar.gz.sha256' \
  --exclude="$repo_name/deployment/kubernetes/*.env" \
  --exclude="$repo_name/deployment/data/*.env" \
  --exclude="$repo_name/m5-runs" \
  --exclude="$repo_name/m6-runs" \
  --exclude="$repo_name/m7-runs" \
  --exclude="$repo_name/m8-runs" \
  --exclude="$repo_name/m9-runs" \
  --exclude="$repo_name/m5-*.yaml" \
  --exclude="$repo_name/m6-*.yaml" \
  --exclude="$repo_name/m7-*.yaml" \
  --exclude="$repo_name/m8-*.yaml" \
  --exclude="$repo_name/m9-*.yaml" \
  "$repo_name"

tar -tzf "$temporary" >/dev/null
mv -f -- "$temporary" "$output"
trap - EXIT

output_dir="$(dirname -- "$output")"
output_name="$(basename -- "$output")"
(cd "$output_dir" && sha256sum "$output_name" > "$output_name.sha256")
chmod 0644 "$output" "$output.sha256"

echo "source archive: $output"
echo "checksum: $output.sha256"
du -h "$output"
