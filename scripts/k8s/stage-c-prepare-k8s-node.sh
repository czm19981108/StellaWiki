#!/usr/bin/env bash
# Prepare only the control-plane and worker nodes for kubeadm.
# Usage: bash stage-c-prepare-k8s-node.sh --apply
set -euo pipefail

if [[ "${1:-}" != "--apply" ]]; then
  echo "refusing to modify the host without --apply" >&2
  exit 2
fi
if [[ "$(id -u)" -ne 0 ]]; then
  echo "run as root" >&2
  exit 1
fi
if ip -4 address show | grep -qw 12.103.47.194; then
  echo "refusing to prepare the dedicated data node 12.103.47.194 as Kubernetes" >&2
  exit 1
fi
if ! ip -4 address show | grep -Eqw '12\.103\.47\.[0-9]+'; then
  echo "this script expects a StellaWiki Kubernetes node on 12.103.47.0/24" >&2
  exit 1
fi

timestamp="$(date +%Y%m%d-%H%M%S)"
fstab_backup="/etc/fstab.stellawiki.bak.$timestamp"
sysctl_conf_backup="/etc/sysctl.conf.stellawiki.bak.$timestamp"

cp -a /etc/fstab "$fstab_backup"
swapoff -a
temp_fstab="$(mktemp /etc/fstab.stellawiki.XXXXXX)"
awk '
  /^[[:space:]]*#/ || NF < 3 || $3 != "swap" { print; next }
  { print "# StellaWiki disabled for Kubernetes: " $0 }
' /etc/fstab > "$temp_fstab"
cat "$temp_fstab" > /etc/fstab
rm -f "$temp_fstab"

cat > /etc/modules-load.d/stellawiki-k8s.conf <<'EOF'
overlay
br_netfilter
vxlan
EOF
modprobe overlay
modprobe br_netfilter
modprobe vxlan

sysctl_file="/etc/sysctl.d/99-zz-stellawiki-k8s.conf"
# Remove the file created by earlier StellaWiki script versions.  The new name
# sorts after common Kylin files such as 99-sysctl.conf.
rm -f /etc/sysctl.d/99-stellawiki-k8s.conf
cat > "$sysctl_file" <<'EOF'
net.bridge.bridge-nf-call-iptables = 1
net.bridge.bridge-nf-call-ip6tables = 1
net.ipv4.ip_forward = 1
net.ipv4.conf.all.rp_filter = 0
net.ipv4.conf.default.rp_filter = 0
EOF

# Kylin loads /etc/sysctl.conf after the sysctl.d files. Replace active values
# there so they cannot undo Kubernetes forwarding or Flannel VXLAN routing.
cp -a /etc/sysctl.conf "$sysctl_conf_backup"
temp_sysctl_conf="$(mktemp /etc/sysctl.conf.stellawiki.XXXXXX)"
awk '
  BEGIN { forward = 0; all_rpf = 0; default_rpf = 0 }
  /^[[:space:]]*net\.ipv4\.ip_forward[[:space:]]*=/ {
    if (!forward) {
      print "net.ipv4.ip_forward = 1"
      forward = 1
    }
    next
  }
  /^[[:space:]]*net\.ipv4\.conf\.all\.rp_filter[[:space:]]*=/ {
    if (!all_rpf) {
      print "net.ipv4.conf.all.rp_filter = 0"
      all_rpf = 1
    }
    next
  }
  /^[[:space:]]*net\.ipv4\.conf\.default\.rp_filter[[:space:]]*=/ {
    if (!default_rpf) {
      print "net.ipv4.conf.default.rp_filter = 0"
      default_rpf = 1
    }
    next
  }
  { print }
  END {
    if (!forward || !all_rpf || !default_rpf) {
      print ""
      print "# StellaWiki Kubernetes node networking"
      if (!forward) print "net.ipv4.ip_forward = 1"
      if (!all_rpf) print "net.ipv4.conf.all.rp_filter = 0"
      if (!default_rpf) print "net.ipv4.conf.default.rp_filter = 0"
    }
  }
' /etc/sysctl.conf > "$temp_sysctl_conf"
cat "$temp_sysctl_conf" > /etc/sysctl.conf
rm -f "$temp_sysctl_conf"

sysctl --system >/dev/null
# Apply our file explicitly after the full system load, because /etc/sysctl.conf
# or a same-priority vendor file may otherwise overwrite these values.
sysctl -p "$sysctl_file" >/dev/null

# Existing interfaces keep their own rp_filter value. Apply the Flannel-safe
# value to every current interface; the default setting covers future ones.
for rp_filter_file in /proc/sys/net/ipv4/conf/*/rp_filter; do
  printf '0\n' > "$rp_filter_file"
done

for setting in \
  net.bridge.bridge-nf-call-iptables \
  net.bridge.bridge-nf-call-ip6tables \
  net.ipv4.ip_forward; do
  actual_value="$(sysctl -n "$setting")"
  if [[ "$actual_value" != "1" ]]; then
    echo "failed to apply $setting=1; actual value=$actual_value" >&2
    exit 1
  fi
done
for setting in \
  net.ipv4.conf.all.rp_filter \
  net.ipv4.conf.default.rp_filter; do
  actual_value="$(sysctl -n "$setting")"
  if [[ "$actual_value" != "0" ]]; then
    echo "failed to apply $setting=0; actual value=$actual_value" >&2
    exit 1
  fi
done
for rp_filter_file in /proc/sys/net/ipv4/conf/*/rp_filter; do
  actual_value="$(cat "$rp_filter_file")"
  if [[ "$actual_value" != "0" ]]; then
    echo "failed to disable rp_filter on $rp_filter_file; actual value=$actual_value" >&2
    exit 1
  fi
done

echo "host prerequisites applied"
echo "fstab backup: $fstab_backup"
echo "sysctl.conf backup: $sysctl_conf_backup"
echo "sysctl config: $sysctl_file"
echo "recovery: cp -a '$fstab_backup' /etc/fstab && swapon -a"
echo "active swap entries:"
cat /proc/swaps
lsmod | grep -E '^(overlay|br_netfilter|vxlan)[[:space:]]'
sysctl net.bridge.bridge-nf-call-iptables \
  net.bridge.bridge-nf-call-ip6tables \
  net.ipv4.ip_forward \
  net.ipv4.conf.all.rp_filter \
  net.ipv4.conf.default.rp_filter
