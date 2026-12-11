#!/usr/bin/env bash
# Usage: bash import-data-images.sh --apply IMAGE_DIR
set -euo pipefail

if [[ "${1:-}" != "--apply" || "$#" -ne 2 ]]; then
  echo "usage: bash $0 --apply IMAGE_DIR" >&2
  exit 2
fi
if [[ "$(id -u)" -ne 0 ]] || ! ip -4 address show | grep -qw 12.103.47.194; then
  echo "run as root on 12.103.47.194" >&2
  exit 1
fi

image_dir="$2"
pg_tar="$image_dir/pgvector-0.8.6-pg17-bookworm.tar"
rabbit_tar="$image_dir/rabbitmq-4.1.8-management-alpine.tar"

check_and_load() {
  local file="$1" expected_sha="$2" image="$3" actual_sha
  [[ -f "$file" ]] || { echo "missing image archive: $file" >&2; exit 1; }
  actual_sha="$(sha256sum "$file" | awk '{print $1}')"
  [[ "$actual_sha" == "$expected_sha" ]] || {
    echo "SHA256 mismatch: $file" >&2
    echo "expected: $expected_sha" >&2
    echo "actual:   $actual_sha" >&2
    exit 1
  }
  nerdctl load -i "$file"
  nerdctl image inspect "$image" >/dev/null
  echo "verified image: $image"
}

check_and_load "$pg_tar" \
  31eb352ea227efe9bb04766a894d8e345db4e8a49817b4dde0778da16fa11a16 \
  pgvector/pgvector:0.8.6-pg17-bookworm
check_and_load "$rabbit_tar" \
  c8a9f1312bf1b952b21a6f2b5be4b42125d36cfa2689da81ba05c1c790761bfb \
  rabbitmq:4.1.8-management-alpine
