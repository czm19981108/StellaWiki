#!/usr/bin/env bash
# Initialize the fixed StellaWiki test control plane after all offline images exist.
# Usage: bash stage-f-init-control-plane.sh --apply KUBEADM_CONFIG IMAGE_LIST FLANNEL_MANIFEST
set -euo pipefail

if [[ "${1:-}" != "--apply" || "$#" -ne 4 ]]; then
  echo "usage: bash $0 --apply KUBEADM_CONFIG IMAGE_LIST FLANNEL_MANIFEST" >&2
  exit 2
fi
if [[ "$(id -u)" -ne 0 ]]; then
  echo "run as root" >&2
  exit 1
fi
if ! ip -4 address show | grep -qw '12.103.47.192'; then
  echo "this script is only for control-plane node 12.103.47.192" >&2
  exit 1
fi
if [[ "$(hostname)" != "stellawiki-k8s-cp01" ]]; then
  echo "expected hostname stellawiki-k8s-cp01; actual=$(hostname)" >&2
  exit 1
fi
if [[ -e /etc/kubernetes/admin.conf ]]; then
  echo "the control plane already appears initialized; refusing to run kubeadm init again" >&2
  exit 1
fi
if [[ -d /etc/kubernetes/manifests ]] && \
   find /etc/kubernetes/manifests -mindepth 1 -maxdepth 1 -type f -print -quit | grep -q .; then
  echo "static Pod manifests already exist; refusing to run kubeadm init again" >&2
  exit 1
fi
if [[ -d /var/lib/etcd/member ]]; then
  echo "etcd member data already exists; refusing to run kubeadm init again" >&2
  exit 1
fi

config="$2"
image_list="$3"
flannel_manifest="$4"
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
for file in "$config" "$image_list" "$flannel_manifest"; do
  if [[ ! -f "$file" ]]; then
    echo "required file not found: $file" >&2
    exit 1
  fi
done
for command_name in kubeadm kubelet kubectl containerd ctr crictl; do
  if ! command -v "$command_name" >/dev/null 2>&1; then
    echo "required command not found: $command_name" >&2
    exit 1
  fi
done

systemctl is-active --quiet containerd
crictl info >/dev/null
getent hosts stellawiki-k8s-api | grep -qw '12.103.47.192'
grep -Eq '^[[:space:]]*SystemdCgroup[[:space:]]*=[[:space:]]*true' /etc/containerd/config.toml
grep -Eq "^[[:space:]]*sandbox[[:space:]]*=[[:space:]]*['\"]registry\.k8s\.io/pause:3\.10\.2['\"]" /etc/containerd/config.toml
grep -Fq '"Network": "10.244.0.0/16"' "$flannel_manifest"
grep -Fq 'ghcr.io/flannel-io/flannel-cni-plugin:v1.9.1-flannel2' "$flannel_manifest"
grep -Fq 'ghcr.io/flannel-io/flannel:v0.28.8' "$flannel_manifest"

bash "$script_dir/audit-node.sh" k8s
kubeadm config validate --config "$config"
generated_images="$(mktemp /tmp/stellawiki-kubeadm-images.XXXXXX)"
trap 'rm -f "$generated_images"' EXIT
kubeadm config images list --config "$config" > "$generated_images"
while IFS= read -r image; do
  [[ -z "$image" ]] && continue
  if ! grep -Fxq "$image" "$image_list"; then
    echo "kubeadm requires an image absent from the StellaWiki list: $image" >&2
    exit 1
  fi
done < "$generated_images"

local_images="$(ctr --namespace k8s.io images list --quiet)"
missing_images=0
while IFS= read -r image; do
  [[ -z "$image" ]] && continue
  if ! grep -Fxq "$image" <<< "$local_images"; then
    echo "missing containerd image: $image" >&2
    missing_images=1
  fi
done < "$image_list"
if [[ "$missing_images" -ne 0 ]]; then
  echo "import every listed image before kubeadm init" >&2
  exit 1
fi

if ! kubeadm init --config "$config"; then
  echo >&2
  echo "kubeadm init failed; preserve the partial state and collect evidence before retrying or resetting:" >&2
  echo "bash $script_dir/collect-control-plane-failure.sh > control-plane-failure.txt 2>&1" >&2
  exit 1
fi

install -d -m 0700 /root/.kube
install -m 0600 /etc/kubernetes/admin.conf /root/.kube/config
export KUBECONFIG=/etc/kubernetes/admin.conf
kubectl apply -f "$flannel_manifest"
kubectl wait --for=condition=Ready node/stellawiki-k8s-cp01 --timeout=300s
kubectl get nodes -o wide
kubectl get pods -A -o wide

echo
echo "worker join command (valid for 24 hours):"
join_command="$(kubeadm token create --ttl 24h --print-join-command)"
echo "$join_command --cri-socket unix:///run/containerd/containerd.sock --node-name stellawiki-k8s-wk01 --ignore-preflight-errors=SystemVerification"
