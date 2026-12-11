# M2 仓库导入与扫描任务（测试环境）

## 准备

下面命令按顺序执行。将示例 Git 地址、仓库地址及镜像前缀换成实际值；代码和镜像包必须来自**包含 M2 代码的同一版 StellaWiki 项目**。示例新标签为 `0.1.0-test.2`，不要覆盖已部署的 `0.1.0-test.1`；若 `.2` 已存在，则选一个未使用的新标签并在下方命令中一致替换。

### 1. 复用 cc-runner 现行 SSH 私钥

不再生成新密钥，也不要求 Git 管理员重新配置。你已确认现行 cc-runner 的 `SSH_DIR=/opt/cc-runner/ssh`，其中只有 `id_rsa` 与 `id_rsa.pub`。StellaWiki **只需要私钥** `id_rsa`；公钥、`known_hosts`、SSH `config` 和 `.env` 均不复制。先在**正在运行 cc-runner 的服务器**确认私钥文件存在，不要打印其内容：

```bash
sudo stat -c '%n 权限=%a 大小=%s字节' /opt/cc-runner/ssh/id_rsa
```

如果这条命令找不到文件，先重新核对 cc-runner 实际部署主机和 `SSH_DIR`，不要复制其他密钥。在控制节点 `.192` 执行：

```bash
install -d -m 0700 /root/stellawiki-git-ssh
```

回到 cc-runner 服务器，通过行内 SSH 安全复制私钥到 `.192`；目标文件名特意与先前可能生成的密钥不同，避免覆盖：

```bash
sudo scp /opt/cc-runner/ssh/id_rsa \
  root@12.103.47.192:/root/stellawiki-git-ssh/cc-runner-id_rsa
```

如果服务器间不允许 `scp`，使用行内批准的安全文件传输方式复制**同一个私钥文件**到上述路径；不要通过聊天、截图或外网中转。然后在 `.192` 执行：

```bash
chmod 700 /root/stellawiki-git-ssh
chmod 600 /root/stellawiki-git-ssh/cc-runner-id_rsa
test -s /root/stellawiki-git-ssh/cc-runner-id_rsa && echo '私钥文件已就位'
```

复用 cc-runner 密钥意味着 StellaWiki 拥有该密钥原有的仓库访问范围；确认这种权限共享符合行内要求。复制不会更改 cc-runner 原文件或现有容器。

### 2. 从工作节点验证 Git 端口并创建 Secret

截图中 `SSH port reachable` 已出现，说明端口测试成功；前面的 `shell-init: error retrieving current directory` 是当前工作目录已被删除，与 SSH 连接无关。先 `cd /`，再从 `.193` 重试。以下用你截图中的 `dev.nbcb.com:30004` 作示例；如实际地址不同，改为 Git 页面显示的 SSH 主机与端口：

```bash
cd /
GIT_HOST=dev.nbcb.com
GIT_PORT=30004
getent ahostsv4 "$GIT_HOST"
timeout 5 bash -c "</dev/tcp/$GIT_HOST/$GIT_PORT" && echo 'SSH port reachable'
```

无需执行 `ssh-keyscan`，也无需传输 `known_hosts`。在 `.192` 创建仅含私钥的 Secret，并核对键名：

```bash
kubectl -n stellawiki create secret generic stellawiki-git-ssh \
  --from-file=id_rsa=/root/stellawiki-git-ssh/cc-runner-id_rsa \
  --dry-run=client -o yaml | kubectl apply -f -
kubectl -n stellawiki get secret stellawiki-git-ssh \
  -o go-template='{{range $k, $_ := .data}}{{$k}}{{"\n"}}{{end}}'
```

应只看到 `id_rsa` 一个键，不要输出 Secret 内容。Worker 将私钥只读挂载到 `/run/secrets/stellawiki-git-ssh`，使用 `BatchMode=yes`、`StrictHostKeyChecking=accept-new`，首次 Git 连接自动接受主机密钥并写入容器内的 `/tmp/stellawiki-known_hosts`；后续同一 Pod 内主机密钥变化会被拒绝。Pod 重建后 `/tmp` 会清空，需要再次首次接受。此方式省去人工核对，但首次连接存在信任错误主机的风险；仅在你认可的内网环境使用。有交互式口令的私钥不能使用。Secret 创建成功后，可按内部密钥管理要求安全清除 `.192` 上的临时私钥副本；不要在创建 Secret 前删除。

### 3. 构建、导入、推送并部署 M2 镜像

在**外网 amd64 构建机**放置最新版完整 StellaWiki 项目，在项目根目录执行（脚本同时打包 API、Worker、Web；API/Worker 镜像均包含 M2 代码、Git、OpenSSH、PyYAML）：

```bash
cd /path/to/StellaWiki
bash scripts/build/build-and-save-images.sh \
  0.1.0-test.2 \
  stellawiki-app-images-0.1.0-test.2-amd64.tar
sha256sum -c stellawiki-app-images-0.1.0-test.2-amd64.tar.sha256
```

用获批准的离线介质将 `.tar` 和 `.tar.sha256` **两个文件**送到 `.193` 的 `/opt/stellawiki-offline/app/`；将同版项目代码更新到 `.193` 和 `.192` 的 `/opt/stellawiki/`。不要传输内网 SSH 私钥到外网。在 `.193` 项目根目录执行：

```bash
cd /opt/stellawiki
bash scripts/k8s/import-stellawiki-images.sh --apply \
  /opt/stellawiki-offline/app/stellawiki-app-images-0.1.0-test.2-amd64.tar \
  0.1.0-test.2
bash scripts/k8s/push-stellawiki-images.sh --apply \
  deployment/kubernetes/registry-push.env \
  0.1.0-test.2
```

沿用已验证可用的 `registry-push.env`，尤其注意 HTTP 制品库的 `:80` 和 `REGISTRY_INSECURE=true`；不要把文件内容拍照或贴到日志。当前测试环境固定使用完整前缀 `arti.nb.cn:80/public-project/fenjin-situat/213734-stella-wiki`，后续阶段无需重复记录。仅当制品库项目发生迁移时才以推送脚本输出为准：

```bash
cd /opt/stellawiki
bash scripts/k8s/deploy-stellawiki.sh --apply \
  'arti.nb.cn:80/public-project/fenjin-situat/213734-stella-wiki' \
  0.1.0-test.2 \
  deployment/kubernetes/stellawiki-secrets.env \
  deployment/kubernetes/stellawiki-app.yaml
kubectl -n stellawiki rollout status deployment/stellawiki-worker --timeout=300s
kubectl -n stellawiki get pods -o wide
```

沿用已验证的 `stellawiki-secrets.env`，其中制品库地址必须与推送时的地址及端口一致。Deployment 更新后，先确认新 Worker Pod 为 `Running`/`Ready`，再执行下方导入。现有镜像导入与制品库排障细节见 `test-deployment-runbook.md`、`internal-registry-push.md`。

## 导入

在 `.192` 项目根目录建立 UTF-8 导入文件，二选一。把仓库名称与 URL 换成**刚授予只读密钥权限**的真实试扫仓库；非标准端口要使用 `ssh://git@主机:端口/组织/仓库.git` 格式，不能使用不带端口的 `git@主机:组织/仓库.git`。CSV 格式：

```csv
name,ssh_url
demo,ssh://git@dev.nbcb.com:30004/team/demo.git
```

或 YAML 格式：

```yaml
repositories:
  - name: demo
    ssh_url: ssh://git@dev.nbcb.com:30004/team/demo.git
```

文件仅包含名称和 SSH URL，不包含密码、Token 或私钥。当前只接受 `git@host:path` 和 `ssh://`；同一个文件中不允许重复 URL。

例如使用 YAML 时，在 `.192` 项目根目录操作：

```bash
cd /opt/stellawiki
vi repos.yaml
POD_NAME="$(kubectl -n stellawiki get pod \
  -l app=stellawiki-worker \
  -o jsonpath='{.items[0].metadata.name}')"
test -n "$POD_NAME" || { echo 'Worker Pod not found' >&2; exit 1; }
kubectl -n stellawiki wait --for=condition=Ready "pod/$POD_NAME" --timeout=180s
kubectl -n stellawiki cp repos.yaml "$POD_NAME:/tmp/repos.yaml"
kubectl -n stellawiki exec "$POD_NAME" -- \
  python -m stellawiki.batch_import /tmp/repos.yaml
kubectl -n stellawiki exec "$POD_NAME" -- \
  python -m stellawiki.task_status --limit 20
```

`vi repos.yaml` 时粘贴上方 YAML 示例并替换实际值；已有文件则跳过编辑。若选择 CSV，把示例中的 `repos.yaml` 统一改为 `repos.csv`。也可以在已安装后端运行依赖、能访问 PostgreSQL 的管理机上执行 `python3 scripts/import_repositories.py repos.yaml` 和 `python3 scripts/show_scan_tasks.py`。

首次导入会建立 `repositories`、`scan_tasks` 表。重复导入正在排队或运行的仓库不会创建第二个活动任务；已完成或最终失败的仓库可重新导入生成新任务。

## 验收与边界

在控制节点 `.192` 的 StellaWiki 项目根目录执行以下脚本。当前只需准备一个**只有一行**的 `small-repo.yaml`，指向可访问的小型仓库。脚本依赖本机 `kubectl`、`python3`，以及新版 Worker 镜像中的 JSON 状态命令。每次输出尽量保持在一屏内。

1. 正常试扫（输出 `task=数字`，后续替换 `TASK_ID`）：

   ```bash
   bash scripts/m2/01-small-repo.sh small-repo.yaml
   ```

   脚本轮询 `queued` → `running` → `succeeded`，检查默认分支和 40 位 Commit。默认最多等待 900 秒；可用 `M2_TIMEOUT_SECONDS=1800` 调整。

2. 日志及错误摘要审计：

   ```bash
   bash scripts/m2/02-log-audit.sh TASK_ID
   ```

   脚本不打印原始日志，仅检查最近 80 行中的常见凭据模式，并显示简短错误摘要。自动检查不能证明绝对无泄漏，仍需在受控终端人工复核。

3. 失败重试及租约恢复（**可选，不阻塞本轮验收**）：

   只有将来能提供明确无权限的**测试**仓库时，才准备 `denied-repo.yaml` 并执行：

   ```bash
   bash scripts/m2/03-retry-lease.sh retry denied-repo.yaml
   ```

   应在 3 次尝试后得到 `failed`。当前没有合适仓库时直接跳过，不要用生产仓库或人为修改权限制造失败。要验证 Worker 中断恢复，另选一个**足够大、扫描能持续超过数十秒的测试仓库**，先执行：

   ```bash
   bash scripts/m2/01-small-repo.sh long-test-repo.yaml --no-wait
   bash scripts/m2/03-retry-lease.sh lease TASK_ID
   ```

   第二条先只预览。确认目标任务仍为 `running`、只有它一个运行任务，并在测试集群执行：

   ```bash
   export M2_TEST_CONTEXT="$(kubectl config current-context)"
   bash scripts/m2/03-retry-lease.sh lease TASK_ID --apply
   ```

   这会**删除当前那个 Worker Pod**，影响它正在执行的任务；脚本只在 `--apply`、上下文匹配且唯一运行任务时执行。`.7` 运行任务每 30 秒正常心跳，数据库瞬时失败时每 5 秒重试，租约 300 秒；脚本等待新 Pod 接手，最多 420 秒。不要在生产集群执行。跳过时记录“重试/租约恢复尚未内网实测”，不得把这两项写成通过。

4. 扫描目录清理及保存结果：

   ```bash
   bash scripts/m2/04-workspace-check.sh TASK_ID
   ```

   任务结束且无其他扫描运行时，脚本核对 `/workspaces` 不剩本次临时目录；成功任务还须有画像和 Commit。M3 深度解析会以 Commit 重新准备工作区。

当前尚未接入管理员身份认证，因此 M2 **只提供管理 CLI，不开放外部写入 API**。本地单元测试覆盖导入文件、URL 校验、Git 命令、画像；PostgreSQL/RabbitMQ/内网 SSH 的联通与故障恢复必须在测试集群实际验收，不能由本地测试代替。
