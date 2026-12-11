#!/usr/bin/env bash
# Usage: bash install-nerdctl-client.sh --apply NERDCTL_ARCHIVE
set -euo pipefail

if [[ "${1:-}" != "--apply" || "$#" -ne 2 ]]; then
  echo "usage: bash $0 --apply NERDCTL_ARCHIVE" >&2
  exit 2
fi
if [[ "$(id -u)" -ne 0 ]] || ! ip -4 address show | grep -qw 12.103.47.193; then
  echo "run as root on 12.103.47.193" >&2
  exit 1
fi

archive="$2"
[[ -f "$archive" ]] || { echo "missing archive: $archive" >&2; exit 1; }
echo 'de3206aeb7cbd5f20f5fb1f55c1e3bf2db1be567812a8a3f5e65eba2488347ee  '"$archive" | sha256sum -c -
tar -C /usr/local/bin -xzf "$archive" nerdctl
/usr/local/bin/nerdctl version
