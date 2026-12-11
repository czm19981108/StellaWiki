# StellaWiki离线资源清单

更新日期：2026-09-20

不是本文件中的所有链接都要立刻下载。资源分为“现在必需”“初始化集群前必需”“部署数据服务时需要”和“构建应用时再需要”四组。项目不会代替用户下载超过50MB的文件。

## 1. 现在必需：两台Kubernetes节点的离线二进制

以下资源需要下载到外网机器、校验后传入内网，并放到`.192`和`.193`的`/opt/stellawiki-offline/k8s`。

| 必需性 | 资源 | 版本/文件名 | 目标节点 | 官方下载地址或发布页 | 校验说明 |
|---|---|---|---|---|---|
| 必需 | containerd静态包 | `containerd-static-2.3.2-linux-amd64.tar.gz` | `.192`、`.193` | https://github.com/containerd/containerd/releases/tag/v2.3.2 | SHA256为`f464e184321f8b576170bdc73dc155f48e6b50931d718f3dcc945746d52138fa`；不要选依赖glibc 2.35的普通包 |
| 必需 | containerd systemd单元 | `containerd.service` | `.192`、`.193` | https://raw.githubusercontent.com/containerd/containerd/v2.3.2/containerd.service | 小文件，记录SHA256 |
| 必需 | runc | `runc.amd64`，v1.4.3 | `.192`、`.193` | https://github.com/opencontainers/runc/releases/tag/v1.4.3 | 发布页SHA256为`f6ae8efc0fa40079e1475e97cbe9d1bd3f106a28d6af78a11d9f1bd565515e60`；v1.5.1在当前Kylin环境触发libpathrs SIGSEGV |
| 必需 | CNI插件 | `cni-plugins-linux-amd64-v1.9.1.tgz` | `.192`、`.193` | https://github.com/containernetworking/plugins/releases/tag/v1.9.1 | 同时下载`.sha256`；预期SHA256为`b98f74a0f8522f0a83867178729c1aa70f2158f90c45a2ca8fa791db1c76b303` |
| 必需 | crictl | `crictl-v1.36.0-linux-amd64.tar.gz` | `.192`、`.193` | https://github.com/kubernetes-sigs/cri-tools/releases/tag/v1.36.0 | 预期SHA256为`83855e114566a8a8c44c548d515670f51de3a5e1da8b2effb59870e2f10c25a3` |
| 必需 | kubeadm | `kubeadm`和`kubeadm.sha256`，v1.36.4 | `.192`、`.193` | https://dl.k8s.io/v1.36.4/bin/linux/amd64/kubeadm | SHA文件：https://dl.k8s.io/v1.36.4/bin/linux/amd64/kubeadm.sha256 |
| 必需 | kubelet | `kubelet`和`kubelet.sha256`，v1.36.4 | `.192`、`.193` | https://dl.k8s.io/v1.36.4/bin/linux/amd64/kubelet | SHA文件：https://dl.k8s.io/v1.36.4/bin/linux/amd64/kubelet.sha256 |
| 必需 | kubectl | `kubectl`和`kubectl.sha256`，v1.36.4 | `.192`；为简化也可放`.193` | https://dl.k8s.io/v1.36.4/bin/linux/amd64/kubectl | SHA文件：https://dl.k8s.io/v1.36.4/bin/linux/amd64/kubectl.sha256 |
| 必需 | kubelet systemd单元 | `kubelet.service` | `.192`、`.193` | https://raw.githubusercontent.com/kubernetes/release/v0.16.2/cmd/krel/templates/latest/kubelet/kubelet.service | 小文件，记录SHA256 |
| 必需 | kubeadm kubelet参数 | `10-kubeadm.conf` | `.192`、`.193` | https://raw.githubusercontent.com/kubernetes/release/v0.16.2/cmd/krel/templates/latest/kubeadm/10-kubeadm.conf | 小文件，记录SHA256 |

Kylin内部YUM源还需要提供以下RPM及其依赖，这些不需要从上述网站下载：

```text
conntrack-tools
socat
ipset
iptables
ethtool
```

## 2. 初始化Kubernetes前必需：清单和容器镜像

| 必需性 | 资源 | 版本 | 官方地址 | 说明 |
|---|---|---|---|---|
| 必需 | Flannel部署清单 | `kube-flannel.yml`，v0.28.8 | https://github.com/flannel-io/flannel/releases/download/v0.28.8/kube-flannel.yml | 小文件；还需要镜像仓库中的Flannel镜像 |
| 必需 | kube-apiserver | `registry.k8s.io/kube-apiserver:v1.36.4` | `registry.k8s.io` | 两台节点均离线导入 |
| 必需 | kube-controller-manager | `registry.k8s.io/kube-controller-manager:v1.36.4` | `registry.k8s.io` | 两台节点均离线导入 |
| 必需 | kube-scheduler | `registry.k8s.io/kube-scheduler:v1.36.4` | `registry.k8s.io` | 两台节点均离线导入 |
| 必需 | kube-proxy | `registry.k8s.io/kube-proxy:v1.36.4` | `registry.k8s.io` | 两台节点均离线导入 |
| 必需 | etcd | `registry.k8s.io/etcd:3.6.8-0` | `registry.k8s.io` | 标签包含`-0` |
| 必需 | CoreDNS | `registry.k8s.io/coredns/coredns:v1.14.2` | `registry.k8s.io` | 路径包含两段`coredns` |
| 必需 | pause | `registry.k8s.io/pause:3.10.2` | `registry.k8s.io` | 同时配置为containerd sandbox镜像 |
| 必需 | Flannel CNI插件 | `ghcr.io/flannel-io/flannel-cni-plugin:v1.9.1-flannel2` | `ghcr.io` | 来自v0.28.8发布清单 |
| 必需 | Flannel | `ghcr.io/flannel-io/flannel:v0.28.8` | `ghcr.io` | 来自v0.28.8发布清单 |

精确纯文本清单位于`deployment/kubernetes/`。当前测试环境采用保留上游名称、离线导入
containerd的方案，不依赖节点访问外网。所有镜像只拉取`linux/amd64`并记录源digest；
内部镜像仓库地址确定后再替换镜像名称，不在当前配置中编造仓库地址。

## 3. 部署数据服务时需要：不是当前Kubernetes前置资源

| 必需性 | 资源 | 当前固定版本 | 目标节点 | 官方地址 | 何时下载 |
|---|---|---|---|---|---|
| 后续必需 | PostgreSQL + pgvector镜像 | `pgvector/pgvector:0.8.6-pg17-bookworm` | `.194` | https://hub.docker.com/r/pgvector/pgvector/tags | 确定数据节点容器运行方案后 |
| 后续必需 | RabbitMQ镜像 | `rabbitmq:4.1.8-management-alpine` | `.194` | https://hub.docker.com/_/rabbitmq/tags | 确定数据节点容器运行方案后 |

`.194`固定使用containerd `2.3.2`、runc `1.4.3`、CNI插件`1.9.1`和nerdctl
`2.3.5` minimal包。nerdctl官方下载地址：

```text
https://github.com/containerd/nerdctl/releases/download/v2.3.5/nerdctl-2.3.5-linux-amd64.tar.gz
SHA256: de3206aeb7cbd5f20f5fb1f55c1e3bf2db1be567812a8a3f5e65eba2488347ee
```

不要使用`nerdctl-full`，因为其中自带的runc版本会覆盖当前Kylin环境已验证的
runc `1.4.3`。

这两个镜像与Kubernetes安装无关，不需要上传到`.192`和`.193`。当前Compose文件使用版本标签；正式转入内部镜像仓库时应记录并固定`linux/amd64` digest。

## 4. 构建StellaWiki应用时再需要

| 必需性 | 资源 | 用途 | 官方地址 |
|---|---|---|---|
| 后续按需 | Python基础镜像 | 构建FastAPI API和Worker镜像 | https://hub.docker.com/_/python |
| 后续按需 | Node.js基础镜像 | 构建Next.js Web镜像 | https://hub.docker.com/_/node |

外网构建固定使用`python:3.13-slim`和`node:22-alpine`并输出一个应用镜像tar包及SHA256。
若要从`.193`将镜像推送到行内OCI制品库，还需将已经下载的
`nerdctl-2.3.5-linux-amd64.tar.gz`复制到`.193`；无需下载nerdctl-full包。

## 5. 离线物料登记要求

每个文件或镜像至少记录：

```text
名称
版本
文件名或镜像引用
来源URL
下载日期
文件大小
SHA256或镜像digest
导入内网后的仓库地址
```

任何SHA256校验失败的文件都不得安装。不要把源代码压缩包误当作Linux amd64发布二进制。
