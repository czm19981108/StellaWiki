#!/usr/bin/env bash
# Repair host networking required by Flannel VXLAN and Kubernetes DNS.
# Run once as root on every control-plane and worker node.
# Usage: bash repair-cluster-dns-node.sh --apply
set -euo pipefail

if [[ "${1:-}" != "--apply" ]]; then
  echo "refusing to modify the host without --apply" >&2
  exit 2
fi
if [[ "$(id -u)" -ne 0 ]]; then
  echo "run as root" >&2
  exit 1
fi
if ! systemctl list-unit-files kubelet.service >/dev/null 2>&1; then
  echo "kubelet.service is not installed on this host" >&2
  exit 1
fi

pod_cidr="${STELLAWIKI_POD_CIDR:-10.244.0.0/16}"
timestamp="$(date +%Y%m%d-%H%M%S)"
sysctl_file=/etc/sysctl.d/99-zzz-stellawiki-overlay.conf
sysctl_backup="${sysctl_file}.bak.${timestamp}"

if [[ -e "$sysctl_file" ]]; then
  cp -a "$sysctl_file" "$sysctl_backup"
fi

cat > "$sysctl_file" <<'EOF'
# Managed by StellaWiki. Flannel VXLAN requires forwarding without strict RPF.
net.bridge.bridge-nf-call-iptables = 1
net.bridge.bridge-nf-call-ip6tables = 1
net.ipv4.ip_forward = 1
net.ipv4.conf.all.rp_filter = 0
net.ipv4.conf.default.rp_filter = 0
EOF

modprobe br_netfilter
modprobe vxlan
sysctl -p "$sysctl_file" >/dev/null

# all/default do not necessarily rewrite values already attached to interfaces.
for rp_filter_file in /proc/sys/net/ipv4/conf/*/rp_filter; do
  printf '0\n' > "$rp_filter_file"
done

for pair in \
  net.bridge.bridge-nf-call-iptables=1 \
  net.bridge.bridge-nf-call-ip6tables=1 \
  net.ipv4.ip_forward=1 \
  net.ipv4.conf.all.rp_filter=0 \
  net.ipv4.conf.default.rp_filter=0; do
  key="${pair%%=*}"
  expected="${pair#*=}"
  actual="$(sysctl -n "$key")"
  [[ "$actual" == "$expected" ]] || {
    echo "$key=$actual; expected $expected" >&2
    exit 1
  }
done
for rp_filter_file in /proc/sys/net/ipv4/conf/*/rp_filter; do
  actual="$(cat "$rp_filter_file")"
  [[ "$actual" == "0" ]] || {
    echo "$rp_filter_file=$actual; expected 0" >&2
    exit 1
  }
done

if systemctl is-active --quiet firewalld 2>/dev/null; then
  default_zone="$(firewall-cmd --get-default-zone)"
  firewall-cmd --quiet --zone="$default_zone" --query-port=8472/udp || \
    firewall-cmd --zone="$default_zone" --add-port=8472/udp
  firewall-cmd --quiet --permanent --zone="$default_zone" --query-port=8472/udp || \
    firewall-cmd --permanent --zone="$default_zone" --add-port=8472/udp
  firewall-cmd --quiet --zone=trusted --query-source="$pod_cidr" || \
    firewall-cmd --zone=trusted --add-source="$pod_cidr"
  firewall-cmd --quiet --permanent --zone=trusted --query-source="$pod_cidr" || \
    firewall-cmd --permanent --zone=trusted --add-source="$pod_cidr"
  echo "firewalld: allowed VXLAN 8472/udp and trusted Pod CIDR $pod_cidr"
else
  echo "firewalld: inactive; no firewall change required"
fi

install -d -m 0755 /var/lib/stellawiki
printf 'repaired_at=%s\npod_cidr=%s\n' "$(date --iso-8601=seconds)" "$pod_cidr" \
  > /var/lib/stellawiki/k8s-network-repair-v1
chmod 0644 /var/lib/stellawiki/k8s-network-repair-v1

echo "PASS node=$(hostname) Flannel/CoreDNS host networking repaired"
echo "sysctl_config=$sysctl_file"
if [[ -e "$sysctl_backup" ]]; then
  echo "previous_config_backup=$sysctl_backup"
fi
