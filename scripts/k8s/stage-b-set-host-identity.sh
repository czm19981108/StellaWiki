#!/usr/bin/env bash
# Configure the fixed StellaWiki test hostnames and /etc/hosts entries.
# Usage: bash stage-b-set-host-identity.sh control|worker|data --apply
set -euo pipefail

role="${1:-}"
apply="${2:-}"
case "$role" in
  control) expected_ip="12.103.47.192"; target_hostname="stellawiki-k8s-cp01" ;;
  worker)  expected_ip="12.103.47.193"; target_hostname="stellawiki-k8s-wk01" ;;
  data)    expected_ip="12.103.47.194"; target_hostname="stellawiki-data01" ;;
  *) echo "usage: bash $0 control|worker|data --apply" >&2; exit 2 ;;
esac

if [[ "$apply" != "--apply" ]]; then
  echo "refusing to modify the host without --apply" >&2
  exit 2
fi
if [[ "$(id -u)" -ne 0 ]]; then
  echo "run as root" >&2
  exit 1
fi
if ! ip -4 address show | grep -qw "$expected_ip"; then
  echo "expected local IPv4 $expected_ip for role $role" >&2
  exit 1
fi

timestamp="$(date +%Y%m%d-%H%M%S)"
backup="/etc/hosts.stellawiki.bak.$timestamp"
cp -a /etc/hosts "$backup"
temp_file="$(mktemp /etc/hosts.stellawiki.XXXXXX)"
awk '!/^12\.103\.47\.(192|193|194)[[:space:]]/' /etc/hosts > "$temp_file"
cat >> "$temp_file" <<'EOF'
12.103.47.192  stellawiki-k8s-cp01 stellawiki-k8s-api
12.103.47.193  stellawiki-k8s-wk01
12.103.47.194  stellawiki-data01
EOF
cat "$temp_file" > /etc/hosts
rm -f "$temp_file"
hostnamectl set-hostname "$target_hostname"

echo "hostname configured: $target_hostname"
echo "backup created: $backup"
getent hosts stellawiki-k8s-cp01 stellawiki-k8s-wk01 stellawiki-data01 stellawiki-k8s-api
