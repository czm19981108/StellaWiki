# Kubernetes安装前置处理方案

更新日期：2026-09-17

## 1. 已确认的服务器

| 角色 | IPv4 | 配置 | 根文件系统 | 是否加入Kubernetes |
|---|---|---:|---:|---|
| 控制节点 | `12.103.47.192` | 16C32G，100GB系统盘 | XFS，约91GB可挂载容量 | 是 |
| 工作节点 | `12.103.47.193` | 32C64G，400GB系统盘 | XFS，约391GB可挂载容量 | 是 |
| 数据节点 | `12.103.47.194` | 16C32G，600GB系统盘 | XFS，约591GB可挂载容量 | 否 |

三台机器均为Kylin Linux Advanced Server V10 (Halberd)、x86_64、内核`4.19.90-89.37.v2401.ky10.x86_64`，位于`12.103.47.0/24`，网关`12.103.47.254`，NTP已同步。SELinux已关闭、firewalld未运行，目前只发现Podman 0.10.1。

## 2. 关键判断

1. 当前为cgroup v1，`stat -fc %T /sys/fs/cgroup`输出`tmpfs`。
2. 行内服务器统一为4.19内核和cgroup v1，无法申请cgroup v2机器。因此cgroup v1是已确认的环境约束，不再作为待解决的申请项。
3. Kubernetes节点均启用了8GB Swap；kubelet默认会因此拒绝启动，应在控制节点和工作节点永久禁用Swap。
4. `overlay`和`br_netfilter`当前未加载；还需确认`vxlan`模块可用。
5. 旧Podman不作为Kubernetes CRI。安装独立containerd，并在kubeadm配置中明确CRI socket。
6. 数据节点不加入Kubernetes，不需要禁用Swap，也不需要加载Kubernetes网络模块。
7. 三台机器均只有一个大的根文件系统。测试期可以使用，但PostgreSQL、RabbitMQ和备份必须分目录设置容量告警；同盘备份不具备主机/磁盘故障恢复能力。

## 3. 建议版本基线

| 组件 | 建议版本 | 说明 |
|---|---|---|
| Kubernetes | `v1.36.4` | 当前受支持版本，生命周期到2027-06-28；比刚发布的1.37更保守 |
| containerd | `v2.3.2` | containerd对Kubernetes 1.36的推荐线为2.3.0+ |
| runc | `v1.4.3` | Kylin 4.19上避开v1.5.1官方二进制的libpathrs崩溃；不复用系统中的1.0.0-rc3 |
| crictl | `v1.36.0` | 与Kubernetes次版本一致 |
| Flannel | `v0.28.8` | 使用VXLAN；适合当前4.19内核，方案简单 |
| kube-proxy | iptables模式 | 不采用已进入弃用路径的IPVS，也不在旧内核上引入nftables变量 |

由于Kubernetes 1.35起cgroup v1被弃用且kubelet默认拒绝启动，本测试集群需要同时：

1. 在kubeadm的节点注册配置中，将`SystemVerification`预检降为警告；
2. 在KubeletConfiguration中显式允许cgroup v1。

```yaml
nodeRegistration:
  ignorePreflightErrors:
    - SystemVerification
```

```yaml
apiVersion: kubelet.config.k8s.io/v1beta1
kind: KubeletConfiguration
cgroupDriver: systemd
failCgroupV1: false
```

`SystemVerification`无法只忽略其中的cgroup v1子项，因此初始化脚本会在kubeadm前再次执行
StellaWiki节点审计，确认Swap、内核模块和sysctl等实际前置条件仍然通过。这是当前行内
环境中的固定兼容配置。它带来一个版本上限风险：Kubernetes未来彻底移除cgroup v1后，
不能直接升级到对应版本。每次升级Kubernetes前必须验证`failCgroupV1`仍然存在且受支持；
在行内服务器基线改变前，不自动跨次版本升级。

## 3.1 阶段A实际结果

`12.103.47.192`和`12.103.47.193`的结果一致：4项失败、1项警告。

- Swap启用：阶段C关闭；
- 两个bridge sysctl不可用：模块存在但未加载，阶段C加载`br_netfilter`后写入；
- `net.ipv4.ip_forward=0`：阶段C调整为1；
- cgroup v1：不是安装错误，使用上述兼容配置；
- `overlay`、`br_netfilter`、`vxlan`均确认存在；
- NTP、磁盘容量和三机互通检查均通过。

`12.103.47.194`为0项失败。该节点不运行kubelet，cgroup v1和Swap无需处理。当前`runc 1.0.0-rc3`与`Podman 0.10.1`均过旧，后续部署数据服务时不复用为Kubernetes运行时。

## 4. 安装前分阶段处理

### 阶段A：不修改系统的核验

在`12.103.47.192`和`12.103.47.193`执行：

```bash
bash scripts/k8s/audit-node.sh k8s
```

在`12.103.47.194`执行：

```bash
bash scripts/k8s/audit-node.sh data
```

重点确认：

- `modinfo overlay`、`modinfo br_netfilter`、`modinfo vxlan`均成功；
- 两个Kubernetes节点可以互相访问TCP 6443/10250及UDP 8472；
- 内部镜像仓库、DNS、NTP、Git服务、模型服务均可从工作节点访问；
- 计划使用的Pod CIDR和Service CIDR不与任何行内网络冲突。

### 阶段B：主机身份与解析

建议主机名：

```text
12.103.47.192  stellawiki-k8s-cp01
12.103.47.193  stellawiki-k8s-wk01
12.103.47.194  stellawiki-data01
```

当前测试环境先使用`stellawiki-k8s-api`作为稳定别名并写入三台机器的`/etc/hosts`。将对应脚本复制到每台服务器后分别执行：

```bash
# 12.103.47.192
bash scripts/k8s/stage-b-set-host-identity.sh control --apply

# 12.103.47.193
bash scripts/k8s/stage-b-set-host-identity.sh worker --apply

# 12.103.47.194
bash scripts/k8s/stage-b-set-host-identity.sh data --apply
```

脚本会验证本机IP、备份`/etc/hosts`、设置主机名并写入统一映射。执行后在三台机器上验证：

```bash
hostname
getent hosts stellawiki-k8s-cp01 stellawiki-k8s-wk01 stellawiki-data01 stellawiki-k8s-api
```

如果以后能够创建内部DNS，应让正式域名指向控制面地址，并在生产集群中使用负载均衡器地址。

### 阶段C：仅处理两个Kubernetes节点

#### C1. 主机参数

在`.192`和`.193`分别执行，严禁在`.194`执行：

```bash
bash scripts/k8s/stage-c-prepare-k8s-node.sh --apply
```

脚本执行以下操作并保留`/etc/fstab`备份：

1. 执行`swapoff -a`并注释`/etc/fstab`中的Swap条目；
2. 加载并持久化以下模块：

   ```text
   overlay
   br_netfilter
   vxlan
   ```

3. 写入并加载以下sysctl：

   ```text
   net.bridge.bridge-nf-call-iptables = 1
   net.bridge.bridge-nf-call-ip6tables = 1
   net.ipv4.ip_forward = 1
   ```

   配置文件使用`/etc/sysctl.d/99-zz-stellawiki-k8s.conf`。当前Kylin环境还会
   在sysctl.d文件之后加载`/etc/sysctl.conf`，因此脚本会备份该文件，并将其中
   生效的`net.ipv4.ip_forward`配置统一为`1`，避免重启后又被改回`0`。
   随后脚本执行`sysctl --system`、再次显式加载StellaWiki配置并逐项校验；
   任何一项不是`1`时都会报错退出，不再误报成功。

如果曾执行过旧版阶段C脚本，更新脚本后可直接重新执行。该脚本可重复运行，
并会删除旧版创建的`/etc/sysctl.d/99-stellawiki-k8s.conf`。每次执行都会生成
带时间戳的`/etc/sysctl.conf.stellawiki.bak.*`备份：

```bash
bash scripts/k8s/stage-c-prepare-k8s-node.sh --apply
sysctl net.bridge.bridge-nf-call-iptables \
  net.bridge.bridge-nf-call-ip6tables \
  net.ipv4.ip_forward
```

如脚本执行完成后或重启后`ip_forward`仍变为`0`，先不要继续安装Kubernetes，
运行以下只读命令定位覆盖来源，并保留完整输出：

```bash
grep -RnsE '^[[:space:]]*net\.ipv4\.ip_forward' \
  /etc/sysctl.conf /etc/sysctl.d /run/sysctl.d /usr/lib/sysctl.d 2>/dev/null
sysctl --system 2>&1 | grep 'net.ipv4.ip_forward'
```

执行后重启两台机器，再次运行审计：

```bash
reboot
# 重新登录后
bash scripts/k8s/audit-node.sh k8s
```

预期结果为0项失败，cgroup v1保留1项已知警告。

#### C2. 安装系统依赖

先查看内部YUM源，不要在依赖缺失时继续安装二进制：

```bash
yum repolist
yum list available conntrack-tools socat ipset iptables ethtool
yum install -y conntrack-tools socat ipset iptables ethtool
```

#### C3. 准备离线目录

把资源表中标记为“现在必需”的文件上传到两台Kubernetes节点的同一目录：

```bash
install -d -m 0755 /opt/stellawiki-offline/k8s
cd /opt/stellawiki-offline/k8s
ls -lh
```

预期至少包含：

```text
containerd-static-2.3.2-linux-amd64.tar.gz
containerd.service
runc.amd64
cni-plugins-linux-amd64-v1.9.1.tgz
crictl-v1.36.0-linux-amd64.tar.gz
kubeadm  kubeadm.sha256
kubelet  kubelet.sha256
kubectl  kubectl.sha256
kubelet.service
10-kubeadm.conf
```

#### C4. 校验并安装containerd

先计算SHA256，与资源表、发布页或一并下载的SHA256文件逐项比较，任何不一致都必须停止：

```bash
cd /opt/stellawiki-offline/k8s
sha256sum \
  containerd-static-2.3.2-linux-amd64.tar.gz \
  runc.amd64 \
  cni-plugins-linux-amd64-v1.9.1.tgz \
  crictl-v1.36.0-linux-amd64.tar.gz \
  containerd.service \
  kubelet.service \
  10-kubeadm.conf
```

确认通过后安装：

```bash
tar -C /usr/local -xzf containerd-static-2.3.2-linux-amd64.tar.gz
install -m 0755 runc.amd64 /usr/local/sbin/runc
install -d -m 0755 /opt/cni/bin
tar -C /opt/cni/bin -xzf cni-plugins-linux-amd64-v1.9.1.tgz
tar -C /usr/local/bin -xzf crictl-v1.36.0-linux-amd64.tar.gz crictl
install -m 0644 containerd.service /etc/systemd/system/containerd.service

install -d -m 0755 /etc/containerd
/usr/local/bin/containerd config default > /etc/containerd/config.toml
sed -ri 's/^([[:space:]]*)SystemdCgroup = false/\1SystemdCgroup = true/' /etc/containerd/config.toml
sed -ri 's|^([[:space:]]*)BinaryName =.*|\1BinaryName = "/usr/local/sbin/runc"|' /etc/containerd/config.toml
sed -ri "s|^([[:space:]]*)sandbox =.*|\1sandbox = 'registry.k8s.io/pause:3.10.2'|" /etc/containerd/config.toml
grep -q 'SystemdCgroup = true' /etc/containerd/config.toml
grep -q 'BinaryName = "/usr/local/sbin/runc"' /etc/containerd/config.toml
grep -q "sandbox = 'registry.k8s.io/pause:3.10.2'" /etc/containerd/config.toml

cat > /etc/crictl.yaml <<'EOF'
runtime-endpoint: unix:///run/containerd/containerd.sock
image-endpoint: unix:///run/containerd/containerd.sock
timeout: 10
debug: false
EOF

systemctl daemon-reload
systemctl enable --now containerd
systemctl --no-pager --full status containerd
crictl info
```

containerd 2.3.2普通包依赖glibc 2.35；Kylin V10的glibc版本尚未确认，因此资源表明确选择静态包，避免动态链接版本不兼容。

#### C5. 安装Kubernetes命令和kubelet服务

```bash
cd /opt/stellawiki-offline/k8s
echo "$(cat kubeadm.sha256)  kubeadm" | sha256sum -c -
echo "$(cat kubelet.sha256)  kubelet" | sha256sum -c -
echo "$(cat kubectl.sha256)  kubectl" | sha256sum -c -

install -m 0755 kubeadm kubelet kubectl /usr/local/bin/
sed 's:/usr/bin:/usr/local/bin:g' kubelet.service \
  > /etc/systemd/system/kubelet.service
install -d -m 0755 /etc/systemd/system/kubelet.service.d
sed 's:/usr/bin:/usr/local/bin:g' 10-kubeadm.conf \
  > /etc/systemd/system/kubelet.service.d/10-kubeadm.conf

systemctl daemon-reload
systemctl enable kubelet
kubeadm version
kubelet --version
kubectl version --client
```

此时没有执行`kubeadm init/join`，kubelet尚未形成集群是正常状态。最终kubeadm配置必须包含`failCgroupV1: false`并显式指定`unix:///run/containerd/containerd.sock`。

不要在数据节点执行Swap关闭、Kubernetes模块加载、kubelet或kubeadm安装。

### 阶段D：网络端口与网段

节点间至少需要：

| 来源 | 目标 | 协议/端口 | 用途 |
|---|---|---|---|
| 工作节点、运维终端 | 控制节点 | TCP 6443 | Kubernetes API |
| 控制节点 | 工作节点 | TCP 10250 | kubelet API |
| 两个Kubernetes节点互相 | 对端 | UDP 8472 | Flannel VXLAN |
| 节点互相 | 对端 | ICMP | 基础排障，审计连续探测3次以降低瞬时丢包误报 |

etcd的2379-2380、scheduler的10259和controller-manager的10257只需要控制节点本机访问，不应对无关网段开放。NodePort范围`30000-32767`不要整体向行内网络开放；需要哪个服务再精确放行哪个入口。

候选网段为Pod `10.244.0.0/16`、Service `10.96.0.0/12`，但在确认与行内路由、VPN及现有业务网段均不冲突前不得写入最终配置。

在正式初始化前进行临时监听测试。测试结束后按`Ctrl+C`停止`socat`。

测试工作节点访问控制节点TCP 6443：

```bash
# .192执行
socat -v TCP-LISTEN:6443,reuseaddr -

# .193执行
echo STELLA_TCP_6443 | socat - TCP:12.103.47.192:6443,connect-timeout=3
```

测试控制节点访问工作节点TCP 10250：

```bash
# .193执行
socat -v TCP-LISTEN:10250,reuseaddr -

# .192执行
echo STELLA_TCP_10250 | socat - TCP:12.103.47.193:10250,connect-timeout=3
```

测试Flannel UDP 8472，两个方向都要执行一次：

```bash
# 接收端执行，例如先在.193执行
socat -v UDP-RECVFROM:8472,reuseaddr -

# 发送端执行，例如在.192执行
echo STELLA_UDP_8472 | socat - UDP:12.103.47.193:8472
```

网段初步检查：

```bash
ip route get 10.244.0.1
ip route get 10.96.0.1
```

该命令只能发现本机显式路由，不能证明行内其他路由、专线或VPN不存在冲突，最终仍需网络侧确认。

### 阶段E：数据节点目录

测试期建议：

```text
/srv/stellawiki/postgresql
/srv/stellawiki/rabbitmq
/srv/stellawiki/backups
```

在`.194`执行：

```bash
bash scripts/k8s/stage-e-prepare-data-directories.sh --apply
```

脚本只创建目录并暂时保留`root:root`所有权。PostgreSQL与RabbitMQ最终使用原生包还是容器运行，尚未定案，因此当前不提前写死服务UID。部署对应服务时再分配所有权。

备份目录可以暂存每日备份，但必须再复制到另一台主机或行内备份介质；否则数据盘损坏会同时丢失数据库和备份。

## 5. kubeadm初始化方案

测试环境最终配置、精确镜像清单、离线导入方法和受保护的初始化脚本已经生成，
详见`docs/kubernetes-bootstrap.md`。当前方案固定使用：

1. `stellawiki-k8s-api:6443`作为控制面地址；
2. Pod CIDR `10.244.0.0/16`；
3. Service CIDR `10.96.0.0/12`；
4. 保留上游镜像名称并离线导入containerd，暂不依赖内部镜像仓库；
5. Flannel VXLAN UDP 8472；
6. Kubelet `failCgroupV1: false`兼容当前Kylin cgroup v1。

执行`kubeadm init`前仍必须由用户确认两个集群虚拟网段不与行内路由、VPN、
专线或业务网段冲突。该条件无法通过单机脚本完整证明。

## 6. 验收标准

- 两个Kubernetes节点重启后Swap仍为空；
- `overlay`、`br_netfilter`、`vxlan`均已加载；
- 三项sysctl均为`1`；
- containerd使用systemd cgroup且CRI健康；
- kubelet与containerd cgroup驱动一致；
- 控制节点和工作节点时间同步；
- 节点间所需端口可达；
- 所有二进制、安装包和镜像都有版本、SHA256及内网来源记录；
- 数据节点目录和备份外送位置已确定。
