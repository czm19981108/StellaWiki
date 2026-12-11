# 将StellaWiki镜像从containerd推送到行内制品库

本流程在`12.103.47.193`执行，适用于兼容OCI/Docker Registry V2协议的Harbor、Nexus、
Artifactory等制品库。上传前需要从制品库管理员处取得以下信息：

| 信息 | 示例 | 要求 |
|---|---|---|
| 制品库地址 | `registry.example.internal:443` | 只写`主机:端口`，不带`https://` |
| 项目/命名空间 | `stellawiki` | 提前创建，并授予推送权限 |
| 用户名和密码 | 专用机器人账号 | 至少具备pull、push权限 |
| TLS方式 | 可信HTTPS、内部CA或HTTP | 优先使用可信HTTPS |
| 网络 | `.193 -> 制品库端口` | 必须连通 |

## 1. 准备nerdctl客户端

将已下载的`nerdctl-2.3.5-linux-amd64.tar.gz`传到`.193`的
`/opt/stellawiki-offline/k8s`。该文件是minimal包，不会覆盖已验证的runc `1.4.3`。

```bash
cd /opt/stellawiki
bash scripts/k8s/install-nerdctl-client.sh --apply \
  /opt/stellawiki-offline/k8s/nerdctl-2.3.5-linux-amd64.tar.gz
```

## 2. 确认三个源镜像已经导入

```bash
ctr --namespace k8s.io images list --quiet | grep 'docker.io/stellawiki/'
```

应看到同一版本的`stellawiki-api`、`stellawiki-worker`和`stellawiki-web`。如果没有，先按
测试环境部署手册第4节执行`import-stellawiki-images.sh`。

## 3. 处理TLS

可信HTTPS证书无需额外操作。使用行内CA时，先取得CA证书并执行：

```bash
install -m 0644 registry-ca.crt \
  /etc/pki/ca-trust/source/anchors/stellawiki-registry-ca.crt
update-ca-trust
```

只有测试制品库使用HTTP或自签名证书且暂时无法导入CA时，才设置
`REGISTRY_INSECURE=true`。该模式仅解决本机上传；其他Kubernetes节点以后从制品库拉取时，
仍需单独配置containerd信任关系。

## 4. 填写推送配置

```bash
cd /opt/stellawiki
cp deployment/kubernetes/registry-push.env.example \
  deployment/kubernetes/registry-push.env
chmod 600 deployment/kubernetes/registry-push.env
vi deployment/kubernetes/registry-push.env
```

示例：

```dotenv
REGISTRY_SERVER=registry.example.internal:443
REGISTRY_PROJECT=stellawiki
REGISTRY_USERNAME=robot-stellawiki
REGISTRY_PASSWORD=实际密码
REGISTRY_INSECURE=false
```

## 5. 推送三个镜像

```bash
bash scripts/k8s/push-stellawiki-images.sh --apply \
  deployment/kubernetes/registry-push.env \
  0.1.0-test.1
```

脚本从containerd的`k8s.io`命名空间读取镜像，添加制品库标签并逐个推送。密码通过标准输入
传给nerdctl，临时认证目录会在脚本结束时删除。完成后到制品库页面确认以下三个标签存在：

```text
REGISTRY/PROJECT/stellawiki-api:0.1.0-test.1
REGISTRY/PROJECT/stellawiki-worker:0.1.0-test.1
REGISTRY/PROJECT/stellawiki-web:0.1.0-test.1
```

## 6. 使用制品库镜像部署

在`.192`的`deployment/kubernetes/stellawiki-secrets.env`中填写
`REGISTRY_SERVER`、`REGISTRY_USERNAME`和`REGISTRY_PASSWORD`，然后执行：

```bash
bash scripts/k8s/deploy-stellawiki.sh --apply \
  arti.nb.cn:80/public-project/fenjin-situat/213734-stella-wiki \
  0.1.0-test.1 \
  deployment/kubernetes/stellawiki-secrets.env \
  deployment/kubernetes/stellawiki-app.yaml
```

当前测试环境固定使用上述完整前缀；只有制品库项目迁移时才替换。若仍采用`.193`本地离线镜像，
则继续使用镜像前缀`stellawiki`，无需填写三个`REGISTRY_`字段。
