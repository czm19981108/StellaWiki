#!/usr/bin/env bash
# Read-only facts needed before selecting Kubernetes/containerd/CNI packages.
set -u

section() {
  printf '\n[%s]\n' "$1"
}

section os
cat /etc/os-release 2>/dev/null || true
uname -a

section cpu-memory
nproc 2>/dev/null || true
free -h 2>/dev/null || true

section disks
lsblk -o NAME,TYPE,SIZE,FSTYPE,MOUNTPOINTS 2>/dev/null || true
df -hT 2>/dev/null || true

section cgroup
stat -fc %T /sys/fs/cgroup 2>/dev/null || true
cat /proc/cgroups 2>/dev/null || true

section kernel-modules
lsmod 2>/dev/null | grep -E 'overlay|br_netfilter' || true

section network
ip -brief address 2>/dev/null || true
ip route 2>/dev/null || true
cat /etc/resolv.conf 2>/dev/null || true

section time
timedatectl status 2>/dev/null || true

section security
getenforce 2>/dev/null || true
systemctl is-active firewalld 2>/dev/null || true

section container-tools
for command_name in containerd crictl docker podman kubeadm kubelet kubectl; do
  if command -v "$command_name" >/dev/null 2>&1; then
    "$command_name" --version 2>/dev/null || true
  fi
done
