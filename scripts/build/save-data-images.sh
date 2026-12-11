#!/usr/bin/env bash
# Run on an internet-connected amd64 machine with Docker.
# Usage: bash save-data-images.sh OUTPUT_TAR
set -euo pipefail

if [[ "$#" -ne 1 ]]; then
  echo "usage: bash $0 OUTPUT_TAR" >&2
  exit 2
fi
output="$1"
repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
image_list="$repo_root/deployment/data/images.txt"

while IFS= read -r image; do
  [[ -z "$image" ]] && continue
  docker pull --platform linux/amd64 "$image"
done < "$image_list"
docker image save -o "$output" $(<"$image_list")
sha256sum "$output" > "$output.sha256"
