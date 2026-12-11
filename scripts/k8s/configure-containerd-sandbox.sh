#!/usr/bin/env bash
# Align the containerd 2.x sandbox image with Kubernetes v1.36.4.
# Usage: bash configure-containerd-sandbox.sh --apply
set -euo pipefail

if [[ "${1:-}" != "--apply" ]]; then
  echo "refusing to modify the host without --apply" >&2
  exit 2
fi
if [[ "$(id -u)" -ne 0 ]]; then
  echo "run as root" >&2
  exit 1
fi
if ! ip -4 address show | grep -Eqw '12\.103\.47\.(192|193)'; then
  echo "this script is only for 12.103.47.192 and 12.103.47.193" >&2
  exit 1
fi
if [[ -e /etc/kubernetes/kubelet.conf ]]; then
  echo "this node has already joined a cluster; refusing to restart containerd automatically" >&2
  exit 1
fi

config=/etc/containerd/config.toml
expected_image=registry.k8s.io/pause:3.10.2
if [[ ! -f "$config" ]]; then
  echo "containerd config not found: $config" >&2
  exit 1
fi
for command_name in containerd ctr crictl; do
  if ! command -v "$command_name" >/dev/null 2>&1; then
    echo "required command not found: $command_name" >&2
    exit 1
  fi
done
if ! systemctl is-active --quiet containerd; then
  echo "containerd must be running before this configuration step" >&2
  exit 1
fi
if ! ctr --namespace k8s.io images list --quiet | grep -Fxq "$expected_image"; then
  echo "required sandbox image is not present in containerd: $expected_image" >&2
  exit 1
fi

sandbox_count="$(grep -Ec '^[[:space:]]*sandbox[[:space:]]*=' "$config" || true)"
if [[ "$sandbox_count" -ne 1 ]]; then
  echo "expected exactly one active sandbox entry in $config; found $sandbox_count" >&2
  echo "do not modify the file automatically; inspect the pinned_images section first" >&2
  exit 1
fi

timestamp="$(date +%Y%m%d-%H%M%S)"
backup="$config.stellawiki.bak.$timestamp"
cp -a "$config" "$backup"
sed -ri "s|^([[:space:]]*)sandbox[[:space:]]*=.*|\1sandbox = '$expected_image'|" "$config"

if ! containerd config dump >/dev/null 2>&1; then
  cp -a "$backup" "$config"
  echo "containerd rejected the modified TOML; original config restored from $backup" >&2
  exit 1
fi
if ! systemctl restart containerd; then
  cp -a "$backup" "$config"
  systemctl restart containerd || true
  echo "containerd restart failed; original config restored from $backup" >&2
  journalctl -u containerd -n 50 --no-pager >&2
  exit 1
fi

systemctl is-active --quiet containerd
crictl info >/dev/null
grep -A 2 -B 1 -F "[plugins.'io.containerd.cri.v1.images'.pinned_images]" "$config"
grep -Fq "sandbox = '$expected_image'" "$config"

echo "containerd sandbox image configured: $expected_image"
echo "backup created: $backup"
