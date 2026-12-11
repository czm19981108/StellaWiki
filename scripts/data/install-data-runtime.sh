#!/usr/bin/env bash
# Install the validated containerd stack on the dedicated data VM.
# Usage: bash install-data-runtime.sh --apply /opt/stellawiki-offline/data
set -euo pipefail

if [[ "${1:-}" != "--apply" || "$#" -ne 2 ]]; then
  echo "usage: bash $0 --apply OFFLINE_DIRECTORY" >&2
  exit 2
fi
if [[ "$(id -u)" -ne 0 ]] || ! ip -4 address show | grep -qw 12.103.47.194; then
  echo "run as root on 12.103.47.194" >&2
  exit 1
fi

offline_dir="$2"
for file in \
  containerd-static-2.3.2-linux-amd64.tar.gz \
  containerd.service \
  runc-v1.4.3.amd64 \
  cni-plugins-linux-amd64-v1.9.1.tgz \
  nerdctl-2.3.5-linux-amd64.tar.gz; do
  [[ -f "$offline_dir/$file" ]] || { echo "missing: $offline_dir/$file" >&2; exit 1; }
done

echo 'f6ae8efc0fa40079e1475e97cbe9d1bd3f106a28d6af78a11d9f1bd565515e60  '"$offline_dir/runc-v1.4.3.amd64" | sha256sum -c -
echo 'de3206aeb7cbd5f20f5fb1f55c1e3bf2db1be567812a8a3f5e65eba2488347ee  '"$offline_dir/nerdctl-2.3.5-linux-amd64.tar.gz" | sha256sum -c -
echo 'f464e184321f8b576170bdc73dc155f48e6b50931d718f3dcc945746d52138fa  '"$offline_dir/containerd-static-2.3.2-linux-amd64.tar.gz" | sha256sum -c -
echo 'b98f74a0f8522f0a83867178729c1aa70f2158f90c45a2ca8fa791db1c76b303  '"$offline_dir/cni-plugins-linux-amd64-v1.9.1.tgz" | sha256sum -c -

systemctl disable --now podman.socket 2>/dev/null || true
cat > /etc/modules-load.d/stellawiki-data.conf <<'EOF'
overlay
br_netfilter
EOF
modprobe overlay
modprobe br_netfilter
cat > /etc/sysctl.d/99-stellawiki-data.conf <<'EOF'
net.bridge.bridge-nf-call-iptables = 1
net.bridge.bridge-nf-call-ip6tables = 1
net.ipv4.ip_forward = 1
EOF
sysctl --system >/dev/null

tar -C /usr/local -xzf "$offline_dir/containerd-static-2.3.2-linux-amd64.tar.gz"
install -m 0755 "$offline_dir/runc-v1.4.3.amd64" /usr/local/sbin/runc
install -d -m 0755 /opt/cni/bin /etc/containerd
tar -C /opt/cni/bin -xzf "$offline_dir/cni-plugins-linux-amd64-v1.9.1.tgz"
tar -C /usr/local/bin -xzf "$offline_dir/nerdctl-2.3.5-linux-amd64.tar.gz" nerdctl
install -m 0644 "$offline_dir/containerd.service" /etc/systemd/system/containerd.service

if [[ -f /etc/containerd/config.toml ]]; then
  cp -a /etc/containerd/config.toml /etc/containerd/config.toml.stellawiki.bak
fi
/usr/local/bin/containerd config default > /etc/containerd/config.toml
sed -ri 's/^([[:space:]]*)SystemdCgroup = false/\1SystemdCgroup = true/' /etc/containerd/config.toml
sed -ri 's|^([[:space:]]*)BinaryName =.*|\1BinaryName = "/usr/local/sbin/runc"|' /etc/containerd/config.toml

systemctl daemon-reload
systemctl enable --now containerd
systemctl is-active --quiet containerd
/usr/local/sbin/runc --version | grep -q '^runc version 1.4.3$'
sysctl net.ipv4.ip_forward | grep -q '= 1$'
nerdctl version
echo "data runtime ready"
