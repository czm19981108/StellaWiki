#!/usr/bin/env bash
# Collect read-only evidence after kubeadm has written control-plane manifests
# but the API server did not become reachable. The script intentionally avoids
# printing kubeconfig contents, bootstrap tokens, certificates, or private keys.
set -uo pipefail

if [[ "$(id -u)" -ne 0 ]]; then
  echo "run as root" >&2
  exit 1
fi
if ! ip -4 address show | grep -qw '12.103.47.192'; then
  echo "this script is only for control-plane node 12.103.47.192" >&2
  exit 1
fi

section() {
  printf '\n===== %s =====\n' "$1"
}

run() {
  printf '\n$'
  printf ' %q' "$@"
  printf '\n'
  "$@" 2>&1 || printf '[command exit code: %s]\n' "$?"
}

section "host and time"
run date --iso-8601=seconds
run hostname
run uname -a
run uptime
run ip -brief address

section "filesystem and memory"
run df -h
run df -i
run free -h

section "kernel, cgroup, and security state"
run sysctl net.ipv4.ip_forward
run sysctl net.bridge.bridge-nf-call-iptables
run sysctl net.bridge.bridge-nf-call-ip6tables
run stat -fc %T /sys/fs/cgroup
run mount
if command -v getenforce >/dev/null 2>&1; then
  run getenforce
fi
run systemctl is-active firewalld

section "containerd and kubelet status"
run systemctl --no-pager --full status containerd
run systemctl --no-pager --full status kubelet

section "containerd journal for current boot"
run journalctl -u containerd -b -n 200 --no-pager

section "kubelet journal for current boot"
run journalctl -u kubelet -b -n 300 --no-pager

section "control-plane listeners and local health"
run ss -lntup
if command -v curl >/dev/null 2>&1; then
  run curl --silent --show-error --insecure --max-time 3 https://127.0.0.1:6443/livez
  run curl --silent --show-error --max-time 3 http://127.0.0.1:10248/healthz
fi

section "safe Kubernetes file inventory"
run ls -la /etc/kubernetes
run ls -la /etc/kubernetes/manifests
run ls -la /etc/kubernetes/pki
run ls -la /var/lib/etcd
run ls -la /var/lib/kubelet

section "safe kubelet and runtime settings"
if [[ -f /var/lib/kubelet/config.yaml ]]; then
  run grep -nE '^(cgroupDriver|failCgroupV1|containerRuntimeEndpoint|staticPodPath):' /var/lib/kubelet/config.yaml
fi
if [[ -f /var/lib/kubelet/kubeadm-flags.env ]]; then
  run grep -nE 'KUBELET_KUBEADM_ARGS|container-runtime-endpoint|pod-infra-container-image' /var/lib/kubelet/kubeadm-flags.env
fi
if [[ -f /etc/containerd/config.toml ]]; then
  run grep -nE 'SystemdCgroup|sandbox[[:space:]]*=' /etc/containerd/config.toml
fi
run ctr plugins list
run crictl info

section "CRI pod sandboxes"
run crictl pods

section "CRI containers"
run crictl ps -a

section "control-plane container inspect and logs"
for component in etcd kube-apiserver kube-controller-manager kube-scheduler; do
  printf '\n--- %s ---\n' "$component"
  ids="$(crictl ps -a --name "$component" -q 2>/dev/null || true)"
  if [[ -z "$ids" ]]; then
    echo "no container found"
    continue
  fi
  while IFS= read -r container_id; do
    [[ -z "$container_id" ]] && continue
    echo "container_id=$container_id"
    crictl inspect "$container_id" 2>&1 | tail -n 120 || true
    echo "--- last 250 log lines ---"
    crictl logs "$container_id" 2>&1 | tail -n 250 || true
  done <<< "$ids"
done

section "collection complete"
echo "No kubeconfig content, token, certificate content, or private key was printed."
