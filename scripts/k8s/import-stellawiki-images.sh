#!/usr/bin/env bash
# Usage: bash import-stellawiki-images.sh --apply IMAGE_TAR TAG
set -euo pipefail

if [[ "${1:-}" != "--apply" || "$#" -ne 3 ]]; then
  echo "usage: bash $0 --apply IMAGE_TAR TAG" >&2
  exit 2
fi
if [[ "$(id -u)" -ne 0 ]] || ! ip -4 address show | grep -qw 12.103.47.193; then
  echo "run as root on 12.103.47.193" >&2
  exit 1
fi

archive="$2"
tag="$3"
checksum="$archive.sha256"
[[ "$tag" =~ ^[A-Za-z0-9._-]+$ ]] || { echo "invalid tag" >&2; exit 1; }
[[ "$archive" == *.tar || "$archive" == *.tar.gz ]] || {
  echo "image archive must end with .tar or .tar.gz" >&2
  exit 1
}
[[ -f "$archive" ]] || { echo "missing image archive: $archive" >&2; exit 1; }
[[ -f "$checksum" ]] || { echo "missing checksum file: $checksum" >&2; exit 1; }

(cd "$(dirname -- "$archive")" && sha256sum -c "$(basename -- "$checksum")")
ctr --namespace k8s.io images import "$archive"

for image in \
  "docker.io/stellawiki/stellawiki-api:$tag" \
  "docker.io/stellawiki/stellawiki-worker:$tag" \
  "docker.io/stellawiki/stellawiki-web:$tag"; do
  ctr --namespace k8s.io images list --quiet | grep -Fx "$image" >/dev/null || {
    echo "imported image not found: $image" >&2
    exit 1
  }
  echo "verified image: $image"
done
