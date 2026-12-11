#!/usr/bin/env bash
# Read-only preflight audit for StellaWiki hosts.
# Usage: bash audit-node.sh k8s|data
set -u

role="${1:-}"
if [[ "$role" != "k8s" && "$role" != "data" ]]; then
  echo "usage: bash audit-node.sh k8s|data" >&2
  exit 2
fi

failures=0
warnings=0

pass() { printf '[PASS] %s\n' "$1"; }
warn() { printf '[WARN] %s\n' "$1"; warnings=$((warnings + 1)); }
fail() { printf '[FAIL] %s\n' "$1"; failures=$((failures + 1)); }
info() { printf '[INFO] %s\n' "$1"; }

info "role=$role hostname=$(hostname) kernel=$(uname -r) arch=$(uname -m)"

if [[ -r /etc/os-release ]]; then
  . /etc/os-release
  info "os=${PRETTY_NAME:-unknown}"
fi

cgroup_fs="$(stat -fc %T /sys/fs/cgroup 2>/dev/null || echo unknown)"
if [[ "$cgroup_fs" == "cgroup2fs" ]]; then
  pass "cgroup v2 detected"
elif [[ "$role" == "data" ]]; then
  info "cgroup v1 detected; this is not a blocker because the data node does not run kubelet"
else
  warn "cgroup v1 detected; kubelet requires the StellaWiki failCgroupV1=false compatibility setting"
fi

swap_entries="$(awk 'NR > 1 {count++} END {print count+0}' /proc/swaps 2>/dev/null)"
if [[ "$role" == "k8s" && "$swap_entries" -gt 0 ]]; then
  fail "swap is active on a Kubernetes node"
elif [[ "$swap_entries" -gt 0 ]]; then
  info "swap is active and may remain enabled on the data node"
else
  pass "swap is disabled"
fi

for module_name in overlay br_netfilter vxlan; do
  if modinfo "$module_name" >/dev/null 2>&1; then
    pass "kernel module available: $module_name"
  else
    fail "kernel module unavailable: $module_name"
  fi
done

if [[ "$role" == "k8s" ]]; then
  for setting in \
    net.bridge.bridge-nf-call-iptables \
    net.bridge.bridge-nf-call-ip6tables \
    net.ipv4.ip_forward; do
    value="$(sysctl -n "$setting" 2>/dev/null || echo unavailable)"
    if [[ "$value" == "1" ]]; then
      pass "$setting=1"
    else
      fail "$setting=$value; expected 1"
    fi
  done
  for setting in \
    net.ipv4.conf.all.rp_filter \
    net.ipv4.conf.default.rp_filter; do
    value="$(sysctl -n "$setting" 2>/dev/null || echo unavailable)"
    if [[ "$value" == "0" ]]; then
      pass "$setting=0"
    else
      fail "$setting=$value; expected 0 for Flannel VXLAN"
    fi
  done
  for rp_filter_file in /proc/sys/net/ipv4/conf/*/rp_filter; do
    value="$(cat "$rp_filter_file" 2>/dev/null || echo unavailable)"
    interface_name="$(basename "$(dirname "$rp_filter_file")")"
    if [[ "$value" == "0" ]]; then
      pass "rp_filter[$interface_name]=0"
    else
      fail "rp_filter[$interface_name]=$value; expected 0 for Flannel VXLAN"
    fi
  done
fi

if timedatectl show -p NTPSynchronized --value 2>/dev/null | grep -qx yes; then
  pass "system clock synchronized"
else
  warn "system clock synchronization was not confirmed"
fi

root_available_kb="$(df -Pk / | awk 'NR == 2 {print $4}')"
if [[ "${root_available_kb:-0}" -ge 52428800 ]]; then
  pass "root filesystem has at least 50GiB available"
else
  fail "root filesystem has less than 50GiB available"
fi

for address in 12.103.47.192 12.103.47.193 12.103.47.194; do
  if ip -4 address show | grep -qw "$address"; then
    info "local IPv4=$address"
  elif ping -c 3 -W 2 "$address" >/dev/null 2>&1; then
    pass "host reachable: $address"
  else
    warn "host did not answer ICMP: $address"
  fi
done

for command_name in containerd runc crictl kubeadm kubelet kubectl podman; do
  if command -v "$command_name" >/dev/null 2>&1; then
    version="$($command_name --version 2>/dev/null | head -n 1)"
    info "$command_name: ${version:-version unavailable}"
  fi
done

if [[ "$role" == "k8s" ]]; then
  expected_runc=/usr/local/sbin/runc
  if [[ ! -x "$expected_runc" ]]; then
    fail "containerd runc binary is missing or not executable: $expected_runc"
  else
    configured_runc_version="$($expected_runc --version 2>/dev/null | head -n 1)"
    if grep -q '^runc version 1\.4\.3$' <<< "$configured_runc_version"; then
      pass "containerd runc binary is v1.4.3: $expected_runc"
    else
      fail "containerd runc binary is not v1.4.3: ${configured_runc_version:-version unavailable}"
    fi
  fi
fi

if systemctl is-active --quiet firewalld 2>/dev/null; then
  warn "firewalld is active; verify Kubernetes and Flannel rules"
else
  info "firewalld is inactive"
fi

printf '\nsummary: failures=%d warnings=%d\n' "$failures" "$warnings"
[[ "$failures" -eq 0 ]]
