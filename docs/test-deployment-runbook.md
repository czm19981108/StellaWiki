# StellaWiki测试环境部署手册

更新日期：2026-09-20。本文仅适用于当前三节点测试环境。

## 固定拓扑

| 节点 | 用途 |
|---|---|
| `12.103.47.192` | Kubernetes控制节点和部署操作入口 |
| `12.103.47.193` | StellaWiki API、Worker、Web |
| `12.103.47.194` | PostgreSQL、RabbitMQ和本地备份 |

数据服务采用`.194`本地目录持久化，不使用Kubernetes PV。应用镜像在外部构建机生成并
推送到内部镜像仓库，Kubernetes节点只负责拉取和运行。

## 需要准备的资源

### 数据节点运行时

将以下文件放到`.194`的`/opt/stellawiki-offline/data`：

| 文件 | 版本 | 说明 |
|---|---|---|
| `containerd-static-2.3.2-linux-amd64.tar.gz` | 2.3.2 | 与Kubernetes节点相同 |
| `containerd.service` | 2.3.2 | 官方systemd单元 |
| `runc-v1.4.3.amd64` | 1.4.3 | 必须避开在Kylin上崩溃的1.5.1 |
| `cni-plugins-linux-amd64-v1.9.1.tgz` | 1.9.1 | nerdctl桥接网络 |
| `nerdctl-2.3.5-linux-amd64.tar.gz` | 2.3.5 | 使用minimal包，不使用自带runc的full包 |

数据服务镜像：

```text
pgvector/pgvector:0.8.6-pg17-bookworm
rabbitmq:4.1.8-management-alpine
```

应用构建基础镜像：

```text
python:3.13-slim
node:22-alpine
```

此外还需要内部镜像仓库地址、推送凭据，以及允许`.193`访问`.194`的TCP
`5432`、`5672`；`15672`只供管理员访问。

## 1. 部署PostgreSQL

当前电脑已准备好以下两个离线镜像包：

| 文件 | 当前文件SHA256 |
|---|---|
| `pgvector-0.8.6-pg17-bookworm.tar` | `31eb352ea227efe9bb04766a894d8e345db4e8a49817b4dde0778da16fa11a16` |
| `rabbitmq-4.1.8-management-alpine.tar` | `c8a9f1312bf1b952b21a6f2b5be4b42125d36cfa2689da81ba05c1c790761bfb` |

将这两个文件从`C:\Users\16547\Downloads\StellaWiki数据节点相关资源`传至
`.194`的`/opt/stellawiki-offline/data`。无需再执行
`scripts/build/save-data-images.sh`。运行时文件也放入该目录，然后执行：

```bash
cd /opt/stellawiki
bash scripts/data/install-data-runtime.sh --apply /opt/stellawiki-offline/data
bash scripts/data/import-data-images.sh --apply /opt/stellawiki-offline/data

cp deployment/data/stellawiki-data.env.example \
  deployment/data/stellawiki-data.env
chmod 600 deployment/data/stellawiki-data.env
vi deployment/data/stellawiki-data.env

bash scripts/data/deploy-postgres.sh --apply \
  deployment/data/compose.yml \
  deployment/data/stellawiki-data.env
```

成功标准：`pg_isready`返回accepting connections，扩展列表包含`pg_trgm`和`vector`。

## 2. 部署RabbitMQ

在`.194`继续执行：

```bash
bash scripts/data/deploy-rabbitmq.sh --apply \
  deployment/data/compose.yml \
  deployment/data/stellawiki-data.env
```

成功标准：`rabbitmq-diagnostics`返回Ping succeeded，用户列表包含`stellawiki`。

## 3. 备份与恢复

创建备份：

```bash
bash scripts/data/backup-data.sh --apply
```

该脚本保存PostgreSQL自定义格式逻辑备份、RabbitMQ定义和SHA256。RabbitMQ定义备份包含
用户、vhost、交换机、队列和绑定，但不包含队列内消息；任务事实必须以PostgreSQL为准。

恢复会重建`stellawiki`数据库。必须先将Kubernetes中的API和Worker缩容：

```bash
kubectl -n stellawiki scale deployment/stellawiki-api deployment/stellawiki-worker --replicas=0
```

然后在`.194`执行：

```bash
bash scripts/data/restore-data.sh --apply \
  /srv/stellawiki/backups/YYYYMMDD-HHMMSS
```

恢复完成后再将两个Deployment扩为1。首次上线前必须至少完成一次“备份—恢复—验收”演练。

## 4. 构建三个应用镜像

在外网amd64构建机安装并启动Docker，将完整StellaWiki项目复制到构建机。构建机需要能
获取`python:3.13-slim`、`node:22-alpine`以及Python/npm依赖。在仓库根目录执行：

```bash
bash scripts/build/build-and-save-images.sh \
  0.1.0-test.1 \
  stellawiki-app-images-0.1.0-test.1-amd64.tar
```

脚本生成：

```text
stellawiki-app-images-0.1.0-test.1-amd64.tar
stellawiki-app-images-0.1.0-test.1-amd64.tar.sha256
```

将这两个文件传到`.193`的`/opt/stellawiki-offline/app`，并将最新版项目放到
`/opt/stellawiki`。然后在`.193`执行：

```bash
cd /opt/stellawiki
bash scripts/k8s/import-stellawiki-images.sh --apply \
  /opt/stellawiki-offline/app/stellawiki-app-images-0.1.0-test.1-amd64.tar \
  0.1.0-test.1
```

脚本校验SHA256并将三个镜像导入containerd的`k8s.io`命名空间。当前三个Deployment通过
节点标签固定到`.193`，因此`.192`无需导入。API和Worker共用后端镜像层，但保留不同镜像名。

如果还要将这三个镜像上传到行内制品库，按
[`internal-registry-push.md`](internal-registry-push.md)执行；该步骤不是本地离线部署的前置条件。

## 5. Kubernetes部署和端到端验收

将`deployment/kubernetes/stellawiki-secrets.env.example`复制为私密文件，填写与`.194`
一致的两个密码、模型API Key；本次使用节点离线镜像，将三个`REGISTRY_`字段留空。

在`.192`执行：

```bash
cd /opt/stellawiki
cp deployment/kubernetes/stellawiki-secrets.env.example \
  deployment/kubernetes/stellawiki-secrets.env
chmod 600 deployment/kubernetes/stellawiki-secrets.env
vi deployment/kubernetes/stellawiki-secrets.env

bash scripts/k8s/deploy-stellawiki.sh --apply \
  stellawiki \
  0.1.0-test.1 \
  deployment/kubernetes/stellawiki-secrets.env \
  deployment/kubernetes/stellawiki-app.yaml
```

脚本验证三个Deployment完成滚动发布，并通过API的`/ready`同时验证PostgreSQL和
RabbitMQ。访问入口：

```text
API: http://12.103.47.193:30800
Web: http://12.103.47.193:30080
```

最终验收：

```bash
kubectl -n stellawiki get pods -o wide
curl http://12.103.47.193:30800/health
curl http://12.103.47.193:30800/ready
curl -I http://12.103.47.193:30080/
```

`/ready`必须同时返回`postgres: ok`和`rabbitmq: ok`。
