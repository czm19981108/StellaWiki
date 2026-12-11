#!/usr/bin/env bash
# Prepare directories on the dedicated data VM; no service users are assigned yet.
# Usage: bash stage-e-prepare-data-directories.sh --apply
set -euo pipefail

if [[ "${1:-}" != "--apply" ]]; then
  echo "refusing to modify the host without --apply" >&2
  exit 2
fi
if [[ "$(id -u)" -ne 0 ]]; then
  echo "run as root" >&2
  exit 1
fi
if ! ip -4 address show | grep -qw '12.103.47.194'; then
  echo "this script is only for 12.103.47.194" >&2
  exit 1
fi

install -d -m 0750 -o root -g root \
  /srv/stellawiki/postgresql \
  /srv/stellawiki/rabbitmq \
  /srv/stellawiki/backups

echo "data directories prepared; ownership will be assigned after deployment mode is fixed"
df -hT /srv/stellawiki
ls -ld /srv/stellawiki /srv/stellawiki/*
