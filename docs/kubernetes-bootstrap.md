# StellaWiki测试环境Kubernetes初始化

更新日期：2026-09-18

本文固定用于以下测试环境，不可直接用于生产环境：

| 角色 | 主机名 | IPv4 |
|---|---|---|
| 单控制节点 | `stellawiki-k8s-cp01` | `12.103.47.192` |
| 工作节点 | `stellawiki-k8s-wk01` | `12.103.47.193` |

固定版本为Kubernetes `v1.36.4`、containerd `v2.3.2`和Flannel `v0.28.8`。
控制面入口为`stellawiki-k8s-api:6443`，Pod CIDR为`10.244.0.0/16`，
Service CIDR为`10.96.0.0/12`。

## 1. 初始化前的最后确认

执行初始化即代表已经确认：

1. `10.244.0.0/16`和`10.96.0.0/12`不与行内路由、VPN、专线或业务网段冲突；
2. `.193`可访问`.192:6443`，`.192`可访问`.193:10250`；
3. 两台节点之间允许UDP 8472；
4. 两台节点均已安装并启动containerd、runc、CNI插件、crictl、kubelet和kubeadm；
5. containerd使用systemd cgroup，sandbox镜像为`registry.k8s.io/pause:3.10.2`；
6. 全部镜像已经离线导入两台节点的containerd `k8s.io`命名空间。

如果第1项尚未得到确认，不要执行`kubeadm init`。

当前Kylin使用cgroup v1。Kubernetes 1.35及更高版本要求同时将kubeadm的
`SystemVerification`预检降为警告，并设置kubelet `failCgroupV1: false`。
最终配置已经包含两项设置。由于kubeadm无法只忽略`SystemVerification`内部的cgroup
子项，初始化脚本会先重新运行`audit-node.sh`，以独立确认关键系统条件仍然通过。

## 2. 最终配置与镜像清单

- kubeadm配置：`deployment/kubernetes/kubeadm-init.yaml`
- kubeadm精确镜像：`deployment/kubernetes/images-kubeadm-v1.36.4.txt`
- Kubernetes与Flannel全集：`deployment/kubernetes/images-all-v1.36.4-flannel-v0.28.8.txt`

kubeadm镜像共7个，Flannel镜像共2个。为简化离线试运行，两台节点都导入全部9个镜像。
当前保留上游镜像名；得到内部镜像仓库地址后，再统一修改配置、Flannel清单和镜像标签。

在已安装v1.36.4 kubeadm的机器上复核精确列表：

```bash
kubeadm config validate --config deployment/kubernetes/kubeadm-init.yaml
kubeadm config images list --config deployment/kubernetes/kubeadm-init.yaml
diff -u \
  deployment/kubernetes/images-kubeadm-v1.36.4.txt \
  <(kubeadm config images list --config deployment/kubernetes/kubeadm-init.yaml)
```

## 3. 准备离线镜像包

在能访问上游镜像仓库且安装了Docker的外网机器上，将镜像清单放到当前目录后执行：

```bash
while IFS= read -r image; do
  docker pull --platform linux/amd64 "$image"
done < images-all-v1.36.4-flannel-v0.28.8.txt

docker image save -o stellawiki-k8s-images-amd64.tar \
  $(cat images-all-v1.36.4-flannel-v0.28.8.txt)
sha256sum stellawiki-k8s-images-amd64.tar \
  > stellawiki-k8s-images-amd64.tar.sha256
```

将tar包、SHA256文件、两个镜像清单、`kubeadm-init.yaml`和官方发布的
`kube-flannel.yml`传入内网。Flannel清单必须来自v0.28.8发布资产：

```text
https://github.com/flannel-io/flannel/releases/download/v0.28.8/kube-flannel.yml
```

分别在`.192`和`.193`校验并导入：

```bash
sha256sum -c stellawiki-k8s-images-amd64.tar.sha256
ctr --namespace k8s.io images import stellawiki-k8s-images-amd64.tar
ctr --namespace k8s.io images list --quiet
```

## 4. 对齐containerd sandbox镜像

containerd 2.x配置中必须包含：

```toml
[plugins.'io.containerd.cri.v1.images'.pinned_images]
  sandbox = 'registry.k8s.io/pause:3.10.2'
```

先在`.192`和`.193`分别只读检查：

```bash
grep -A 2 -B 1 -F \
  "[plugins.'io.containerd.cri.v1.images'.pinned_images]" \
  /etc/containerd/config.toml
```

无论当前值是否已经正确，都可以在两台节点分别运行幂等配置脚本：

```bash
bash scripts/k8s/configure-containerd-sandbox.sh --apply
```

脚本只接受恰好一个活动的`sandbox`配置，修改前备份原文件，验证TOML后才重启
containerd；如果配置解析或服务重启失败，会自动恢复备份。成功后再执行：

```bash
systemctl is-active containerd
crictl info
ctr --namespace k8s.io images list --quiet | \
  grep -Fx 'registry.k8s.io/pause:3.10.2'
```

不要把sandbox镜像写成`tag@digest`形式；使用上述固定标签，并在物料登记表中另行记录digest。

## 5. 初始化控制节点

仅在`.192`执行。下面假设文件位于`/opt/stellawiki-k8s`：

```bash
cd /opt/stellawiki-k8s
bash scripts/k8s/stage-f-init-control-plane.sh --apply \
  deployment/kubernetes/kubeadm-init.yaml \
  deployment/kubernetes/images-all-v1.36.4-flannel-v0.28.8.txt \
  kube-flannel.yml
```

脚本先执行只读校验，随后运行`kubeadm init`、安装root用户的kubeconfig、部署Flannel，
最后输出有效期24小时的工作节点加入命令。只有出现以下结果才进入工作节点加入阶段：

```text
stellawiki-k8s-cp01   Ready   control-plane
```

如果只在preflight阶段失败且尚未生成`/etc/kubernetes/admin.conf`，修复配置后可以直接
重新运行脚本。如果已经生成控制面清单或`admin.conf`，不要直接重复执行；先保存完整
输出，再根据故障点决定继续处理或明确执行`kubeadm reset`后重新初始化。

### 控制面等待阶段失败时采集现场

如果输出显示已经写入`/etc/kubernetes/manifests`并启动kubelet，但随后在
`wait-control-plane`阶段出现`.192:6443 connection refused`，说明API Server尚未成功
监听端口。此时不要重新执行初始化脚本，也不要执行`kubeadm reset`。在`.192`执行：

```bash
cd /opt/stellawiki-k8s
bash scripts/k8s/collect-control-plane-failure.sh \
  > control-plane-failure.txt 2>&1
```

诊断脚本只读采集containerd、kubelet、CRI沙箱及四个控制面组件的状态和日志，不输出
kubeconfig正文、令牌、证书正文或私钥。优先检查输出中的`kubelet journal for current
boot`、`CRI containers`、`etcd`和`kube-apiserver`四部分，再决定是原地修复还是清理后
重新初始化。

当前Kylin 4.19环境不得使用runc v1.5.1官方二进制：实测其在
`go-pathrs/libpathrs.ProcfsOpen`中发生SIGSEGV，导致所有Pod sandbox创建失败。固定使用
runc v1.4.3，替换后先用`ctr run`最小测试验证，再清理失败的部分初始化并重新执行阶段F。

## 6. 加入工作节点

将阶段5最后输出的完整命令复制到`.193`执行。命令应包含：

```text
--cri-socket unix:///run/containerd/containerd.sock
--node-name stellawiki-k8s-wk01
--ignore-preflight-errors=SystemVerification
```

然后回到`.192`验收：

```bash
export KUBECONFIG=/etc/kubernetes/admin.conf
kubectl wait --for=condition=Ready node/stellawiki-k8s-wk01 --timeout=300s
kubectl get nodes -o wide
kubectl get pods -A -o wide
```

最终应有两个`Ready`节点，`kube-system`和`kube-flannel`命名空间的Pod均为
`Running`或已正常`Completed`。

`stage-c-prepare-k8s-node.sh` 会把 `net.ipv4.conf.all.rp_filter` 和
`net.ipv4.conf.default.rp_filter` 固定为 `0`，这是 Flannel VXLAN 跨节点
Pod 通信所需的节点条件。每次新增节点都必须先执行该脚本再加入集群；加入后在
新节点执行以下审计，两个值均应为 `0`：

```bash
cd /opt/stellawiki
bash scripts/k8s/audit-node.sh k8s
```

若节点启用了 firewalld，或出现 Pod 内 `getaddrinfo EAI_AGAIN`，按
`docs/m5-wiki-pilot.md` 的“4.1 一次性修复 CoreDNS、Flannel 与 Service
路由”执行节点级和控制面修复，不要把业务配置永久改成 Service ClusterIP。
