#!/usr/bin/env bash
# Rebuild Kubernetes service routing/CoreDNS after the node repair, then verify
# the exact Web -> stellawiki-api DNS and HTTP path used by the portal.
# Usage: bash repair-cluster-dns-control-plane.sh --apply
set -euo pipefail

if [[ "${1:-}" != "--apply" ]]; then
  echo "refusing to change the cluster without --apply" >&2
  exit 2
fi
if [[ "$(id -u)" -ne 0 ]] || ! ip -4 address show | grep -qw 12.103.47.192; then
  echo "run as root on control-plane 12.103.47.192" >&2
  exit 1
fi
command -v kubectl >/dev/null || { echo "kubectl is required" >&2; exit 1; }

diagnostics() {
  rc=$?
  trap - EXIT
  if [[ "$rc" -ne 0 ]]; then
    echo "DNS repair verification failed; collecting non-secret diagnostics" >&2
    kubectl get nodes -o wide >&2 || true
    kubectl -n kube-system get pod -l k8s-app=kube-dns -o wide >&2 || true
    kubectl -n kube-system get service kube-dns -o wide >&2 || true
    kubectl -n kube-system get endpoints kube-dns -o yaml >&2 || true
    kubectl -n kube-system logs deployment/coredns --tail=120 --prefix >&2 || true
    kubectl -n kube-system get pod -l k8s-app=kube-proxy -o wide >&2 || true
    kubectl -n kube-flannel get pod -l app=flannel -o wide >&2 || true
  fi
  exit "$rc"
}
trap diagnostics EXIT

kubectl wait --for=condition=Ready nodes --all --timeout=180s

dns_ip="$(kubectl -n kube-system get service kube-dns -o jsonpath='{.spec.clusterIP}')"
[[ "$dns_ip" =~ ^[0-9]+(\.[0-9]+){3}$ ]] || {
  echo "kube-dns Service has no valid ClusterIP" >&2
  exit 1
}
dns_endpoints="$(kubectl -n kube-system get endpoints kube-dns \
  -o jsonpath='{range .subsets[*].addresses[*]}{.ip}{"\n"}{end}')"
[[ -n "$dns_endpoints" ]] || { echo "kube-dns has no ready endpoint" >&2; exit 1; }

flannel_desired="$(kubectl -n kube-flannel get daemonset kube-flannel-ds \
  -o jsonpath='{.status.desiredNumberScheduled}')"
flannel_ready="$(kubectl -n kube-flannel get daemonset kube-flannel-ds \
  -o jsonpath='{.status.numberReady}')"
[[ "$flannel_desired" == "$flannel_ready" ]] || {
  echo "Flannel is not ready on every node: desired=$flannel_desired ready=$flannel_ready" >&2
  exit 1
}

# firewalld may have installed rules after kube-proxy. Recreate service rules,
# then restart CoreDNS so both its endpoints and listeners are fresh.
kubectl -n kube-system rollout restart daemonset/kube-proxy
kubectl -n kube-system rollout status daemonset/kube-proxy --timeout=300s
kubectl -n kube-system rollout restart deployment/coredns
kubectl -n kube-system rollout status deployment/coredns --timeout=300s
kubectl -n kube-system wait --for=condition=Ready pod \
  -l k8s-app=kube-dns --timeout=300s

api_fqdn=stellawiki-api.stellawiki.svc.cluster.local
kubectl -n stellawiki get service stellawiki-api >/dev/null
api_endpoints="$(kubectl -n stellawiki get endpoints stellawiki-api \
  -o jsonpath='{range .subsets[*].addresses[*]}{.ip}{"\n"}{end}')"
[[ -n "$api_endpoints" ]] || { echo "stellawiki-api has no ready endpoint" >&2; exit 1; }

kubectl -n stellawiki patch configmap stellawiki-config --type merge \
  -p "{\"data\":{\"STELLAWIKI_API_INTERNAL_URL\":\"http://${api_fqdn}:8000\"}}"
kubectl -n stellawiki rollout restart deployment/stellawiki-web
kubectl -n stellawiki rollout status deployment/stellawiki-web --timeout=300s

web_pod="$(kubectl -n stellawiki get pod -l app=stellawiki-web \
  --field-selector=status.phase=Running \
  -o jsonpath='{.items[0].metadata.name}')"
[[ -n "$web_pod" ]] || { echo "no running stellawiki-web Pod" >&2; exit 1; }

echo "== Web Pod resolv.conf =="
kubectl -n stellawiki exec "$web_pod" -- cat /etc/resolv.conf
pod_nameserver="$(kubectl -n stellawiki exec "$web_pod" -- \
  awk '/^nameserver / {print $2; exit}' /etc/resolv.conf)"
[[ "$pod_nameserver" == "$dns_ip" ]] || {
  echo "Web Pod nameserver=$pod_nameserver; expected kube-dns=$dns_ip" >&2
  exit 1
}

kubectl -n stellawiki exec -i "$web_pod" -- \
  env API_FQDN="$api_fqdn" node - <<'JS'
const dns = require('node:dns').promises;
void (async () => {
  for (const name of ['kubernetes.default.svc.cluster.local', process.env.API_FQDN]) {
    const result = await dns.lookup(name);
    console.log(`DNS PASS ${name} -> ${result.address}`);
  }
  const response = await fetch(`http://${process.env.API_FQDN}:8000/ready`);
  if (!response.ok) throw new Error(`API ready returned HTTP ${response.status}`);
  console.log(`HTTP PASS api-ready=${response.status}`);
})().catch((error) => { console.error(error); process.exit(1); });
JS

for path in repositories 'tasks?limit=5' 'model-calls?limit=5'; do
  curl --noproxy '*' --fail --silent --show-error \
    "http://12.103.47.193:30080/backend/v1/$path" >/dev/null
  echo "PROXY PASS $path"
done

trap - EXIT
echo "PASS CoreDNS, Flannel path, kube-proxy service routing, and portal proxy"
