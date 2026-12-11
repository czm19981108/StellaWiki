# M5 Wiki 门户、模型监控与批量试扫

M5 把 M4 已发布的知识快照接入可操作门户：仓库页展示仓库摘要、模块、组件、HTTP 接口、SQL/数据关系和调用关系；任务页展示扫描状态与失败范围；模型页展示真实 Chat/Embedding 请求次数、输入规模、Token（服务返回时）、平均/P95 延迟与失败。页面只读取已发布快照，打开页面本身不会调用模型。

本阶段还提供 1～40 个仓库的批量提交与观察脚本。首轮目标是 30～40 个仓库分三批试扫，用真实耗时、失败分布和模型调用量决定后续增量优化。测试环境长期固定为 2 个 Worker；每个 Worker 的 RabbitMQ `prefetch_count=1`，因此总扫描并发为 2。

## 1. 已完成的外网验证与制品

M5 最终制品为：

```text
stellawiki-app-images-0.1.0-test.7-amd64.tar
SHA-256: 4f2e8a84ec03e03c629671fd1109267ecb148d577e05cb7d8d05a5c14c2b2b80
大小: 193171456 bytes
```

三镜像均为 `linux/amd64`。前端沿用已验收的 `.6` 内容，后端在 `.7` 镜像内运行 32 项测试并全部通过。`.7` 增加模型超时重试、Worker 心跳重试、300 秒租约和旧错误摘要清理。若要在外网复核，不要使用缺少项目依赖的裸机 Python，直接使用已构建镜像：

```bash
cd /path/to/StellaWiki
docker run --rm \
  -v "$PWD/backend/tests:/app/tests:ro" \
  stellawiki/stellawiki-api:0.1.0-test.7 \
  python -m unittest discover -s /app/tests -v
sha256sum -c stellawiki-app-images-0.1.0-test.7-amd64.tar.sha256
```

如需重新构建 `.7`，后端和前端均可复用已验收的 `.6` 镜像层；本次仅修改后端 Worker 及部署参数：

```bash
BACKEND_BASE_IMAGE=stellawiki/stellawiki-api:0.1.0-test.6 \
WEB_BASE_IMAGE=stellawiki/stellawiki-web:0.1.0-test.6 \
  bash scripts/build/build-and-save-images.sh \
  0.1.0-test.7 \
  stellawiki-app-images-0.1.0-test.7-amd64.tar
```

送入内网的资源是同版完整项目、`.tar` 和 `.tar.sha256`。

## 2. `.193` 导入并推送 `.7`

将制品放入 `/opt/stellawiki-offline/app/`，完整项目放入 `/opt/stellawiki`。在工作节点 `.193` 以 root 执行：

```bash
cd /opt/stellawiki
sha256sum -c \
  /opt/stellawiki-offline/app/stellawiki-app-images-0.1.0-test.7-amd64.tar.sha256
bash scripts/k8s/import-stellawiki-images.sh --apply \
  /opt/stellawiki-offline/app/stellawiki-app-images-0.1.0-test.7-amd64.tar \
  0.1.0-test.7
bash scripts/k8s/push-stellawiki-images.sh --apply \
  deployment/kubernetes/registry-push.env \
  0.1.0-test.7
```

预期看到三个 `.7` 镜像完成验证和推送。固定部署前缀为：

```text
arti.nb.cn:80/public-project/fenjin-situat/213734-stella-wiki
```

## 3. `.192` 部署并检查三个服务

在控制节点 `.192` 执行：

```bash
cd /opt/stellawiki
bash scripts/k8s/deploy-stellawiki.sh --apply \
  'arti.nb.cn:80/public-project/fenjin-situat/213734-stella-wiki' \
  0.1.0-test.7 \
  deployment/kubernetes/stellawiki-secrets.env \
  deployment/kubernetes/stellawiki-app.yaml

kubectl -n stellawiki rollout status deployment/stellawiki-api --timeout=300s
kubectl -n stellawiki rollout status deployment/stellawiki-worker --timeout=300s
kubectl -n stellawiki rollout status deployment/stellawiki-web --timeout=300s
kubectl -n stellawiki get pods -o wide
```

当前清单固定 `stellawiki-worker.spec.replicas=2`。全新部署或以后重新执行 `deploy-stellawiki.sh` 都会保持两个 Worker，不会恢复为单并发。确认期望副本和就绪副本均为 2：

```bash
kubectl -n stellawiki get deployment stellawiki-worker \
  -o custom-columns='NAME:.metadata.name,DESIRED:.spec.replicas,READY:.status.readyReplicas,AVAILABLE:.status.availableReplicas'
kubectl -n stellawiki wait \
  --for=condition=Ready pod \
  -l app=stellawiki-worker \
  --timeout=300s
kubectl -n stellawiki get pods \
  -l app=stellawiki-worker \
  -o wide
```

预期看到 `DESIRED=2`、`READY=2`、`AVAILABLE=2`，以及两个不同名称的 Worker Pod。

### 3.1 已部署环境直接调整为并发 2

如果 `.7` 已经部署，但当前仍只有一个 Worker，不必重新导入或推送镜像。直接在 `.192` 执行：

```bash
kubectl -n stellawiki scale \
  deployment/stellawiki-worker \
  --replicas=2
kubectl -n stellawiki rollout status \
  deployment/stellawiki-worker \
  --timeout=300s
kubectl -n stellawiki wait \
  --for=condition=Ready pod \
  -l app=stellawiki-worker \
  --timeout=300s
kubectl -n stellawiki get deployment stellawiki-worker \
  -o custom-columns='NAME:.metadata.name,DESIRED:.spec.replicas,READY:.status.readyReplicas,AVAILABLE:.status.availableReplicas'
kubectl -n stellawiki get pods \
  -l app=stellawiki-worker \
  -o wide
```

如果此时队列已有任务，第二个 Worker 就绪后会领取下一条 queued 任务；正在运行的任务不会被拆分或重复启动。`scale` 只修改集群当前状态；本项目清单也已同步为 `replicas: 2`，所以后续按本文档部署仍会保持并发 2。

确认实际镜像标签与 Web 到 API 的集群内地址：

```bash
kubectl -n stellawiki get deployment \
  stellawiki-api stellawiki-worker stellawiki-web \
  -o custom-columns='NAME:.metadata.name,IMAGE:.spec.template.spec.containers[0].image'
kubectl -n stellawiki get configmap stellawiki-config \
  -o jsonpath='{.data.STELLAWIKI_API_INTERNAL_URL}{"\n"}'
kubectl -n stellawiki get configmap stellawiki-config \
  -o jsonpath='timeout={.data.MODEL_REQUEST_TIMEOUT_SECONDS} attempts={.data.MODEL_REQUEST_MAX_ATTEMPTS} heartbeat={.data.SCAN_HEARTBEAT_SECONDS} retry={.data.SCAN_HEARTBEAT_RETRY_SECONDS} lease={.data.SCAN_LEASE_SECONDS}{"\n"}'
```

预期地址固定为：

```text
http://stellawiki-api.stellawiki.svc.cluster.local:8000
timeout=180 attempts=3 heartbeat=30 retry=5 lease=300
```

这是 Kubernetes Service 的完整域名，不绑定节点 IP、Pod IP 或临时 ClusterIP；以后新增节点或扩容 API Pod 都不需要修改门户配置。部署脚本会在每次部署后从 Web Pod 真实解析该域名，DNS 不通时会失败并指向第 4.1 节的集群修复脚本。继续检查就绪接口、首页与日志：

```bash
curl --fail --silent --show-error http://12.103.47.193:30800/ready \
  | python3 -m json.tool
curl --fail --silent --show-error http://12.103.47.193:30080/ \
  | grep -q 'StellaWiki' && echo 'web PASS'
kubectl -n stellawiki logs deployment/stellawiki-api --tail=100
kubectl -n stellawiki logs \
  -l app=stellawiki-worker \
  --all-containers=true \
  --prefix=true \
  --tail=100
kubectl -n stellawiki logs deployment/stellawiki-web --tail=100
```

日志不得出现 `MODEL_API_KEY` 的值、SSH 私钥或数据库密码。以前为 Git 域名设置过临时 `hostAliases` 的环境，部署会重建 Worker Pod，仍需按 M2 文档恢复该补丁。

## 4. M5 门户和遥测验收

浏览器打开：

```text
http://12.103.47.193:30080/
```

依次检查“总览、知识仓库、扫描任务、模型监控”。选择 M4 已验收仓库，仓库页应能切换仓库摘要、模块、组件、接口、数据关系和调用关系，并显示源码证据。

模型调用监控只记录部署后的新调用，不回填旧版历史。为了让模型监控页产生数据，可先做一次已验收仓库的新扫描，或者执行一次混合查询：

```bash
curl --fail --silent --show-error --get \
  'http://12.103.47.193:30800/api/v1/search' \
  --data-urlencode 'q=哪个模块负责问题查询' \
  --data-urlencode 'mode=hybrid' \
  --data-urlencode 'repository_id=REPOSITORY_ID' \
  --data-urlencode 'limit=5' \
  | python3 -m json.tool
```

随后执行一键验收；第一个参数是仓库编号，第二个是已发布 JSON 中存在的精确字符串，第三个是自然语言问题：

```bash
cd /opt/stellawiki
bash scripts/m5/03-portal-check.sh \
  REPOSITORY_ID \
  'IssueMapper' \
  '哪个模块负责问题查询'
```

预期输出 `PASS portal ...`。脚本验证首页、仓库列表、六类知识文档、精确关键词、任务 API、模型统计 API 和混合检索。模型调用数可以为 0，但执行上述混合查询后应至少新增 1 次 `search-embedding`：

```bash
curl --fail --silent --show-error \
  'http://12.103.47.193:30800/api/v1/model-calls?limit=20' \
  | python3 -m json.tool | less
```

监控只保存低敏统计，不保存 API Key、SSH 密钥、数据库密码、完整 Prompt 或模型完整响应；模型遥测写入失败也不会中断扫描主流程。

如果 `repositories`、`tasks`、`model-calls` 出现 HTTP 500，先不要重新扫描或重建镜像。在 `.192` 执行只读诊断并保存输出：

```bash
cd /opt/stellawiki
bash scripts/m5/00-portal-diagnose.sh \
  2>&1 | tee m5-portal-diagnose.log
```

判断方法：直接 API NodePort 为 500 表示 API 查询或数据库错误；直接 API 为 200、Web proxy 为 500 表示 Web 到 API 的代理/DNS 问题；API Pod 内 `FAIL` 后的异常栈可定位具体 SQL 或序列化问题。脚本不输出 Secret 值，但日志包含内部仓库数量和错误信息，只保留在内网。

### 4.1 一次性修复 CoreDNS、Flannel 与 Service 路由

若日志明确出现 `getaddrinfo EAI_AGAIN stellawiki-api`，而诊断脚本显示直接 API NodePort 为 200，说明 API 与数据库正常，故障位于 Pod 到 CoreDNS 的跨节点网络路径。无需重建或重新导入应用镜像。本项目的修复同时处理以下项目：

- 所有 Kubernetes 节点关闭严格 `rp_filter`，避免 Flannel VXLAN 回包被内核丢弃；
- 保持 bridge netfilter 和 IP 转发；
- firewalld 仅在已启用时放行 VXLAN `8472/udp` 并信任 `10.244.0.0/16` Pod 网段；
- 重建 kube-proxy Service 规则并滚动 CoreDNS；
- 恢复标准 Service FQDN，真实验证 Web Pod DNS、API `/ready` 和三个门户代理接口。

把本次更新后的完整项目同步到 `.192` 和 `.193` 的 `/opt/stellawiki`。先在工作节点 `.193` 执行节点级修复：

```bash
cd /opt/stellawiki
bash scripts/k8s/repair-cluster-dns-node.sh --apply
bash scripts/k8s/audit-node.sh k8s
```

预期出现 `PASS node=stellawiki-k8s-wk01 ...`，审计中的两个 `rp_filter` 均为 `0`。再在控制节点 `.192` 先修复本机，然后统一重建集群规则并验收：

```bash
cd /opt/stellawiki
bash scripts/k8s/repair-cluster-dns-node.sh --apply
bash scripts/k8s/audit-node.sh k8s
bash scripts/k8s/repair-cluster-dns-control-plane.sh --apply \
  2>&1 | tee m5-dns-repair.log

kubectl -n stellawiki get configmap stellawiki-config \
  -o jsonpath='{.data.STELLAWIKI_API_INTERNAL_URL}{"\n"}'
```

最后一个脚本会依次输出两条 `DNS PASS`、一条 `HTTP PASS`、三条 `PROXY PASS`，并以如下内容结束：

```text
PASS CoreDNS, Flannel path, kube-proxy service routing, and portal proxy
```

ConfigMap 的最终值必须是 `http://stellawiki-api.stellawiki.svc.cluster.local:8000`，不能再是数字 ClusterIP。此时刷新浏览器即可。修复脚本可重复执行；它不会删除 Pod 数据、修改业务 Secret 或重建数据库。滚动 kube-proxy、CoreDNS 和 Web 时会有短暂的集群 DNS/门户连接切换，建议在没有正在提交新扫描任务时执行。

以后新增 Kubernetes 节点时，先使用已更新的 `stage-c-prepare-k8s-node.sh --apply`；该脚本已包含相同的 `rp_filter` 持久化设置。若新节点启用了 firewalld，再在该节点补执行 `repair-cluster-dns-node.sh --apply`，随后在 `.192` 重跑控制面修复脚本即可完成全节点验收。

## 5. 准备 30～40 个仓库清单

复用 M2 已验证的 SSH 密钥。建立 `m5-repositories.yaml`，名称在本批内不得重复，URL 必须是 SSH：

```yaml
repositories:
  - name: repository-01
    ssh_url: ssh://git@dev.nbcb.com:30004/group/repository-01.git
  - name: repository-02
    ssh_url: ssh://git@dev.nbcb.com:30004/group/repository-02.git
```

推荐先准备完整 30～40 个仓库清单，再用项目脚本拆成三批：第一批 5 个、第二批 10 个、第三批剩余 15～25 个。`m5-batch-01.yaml` 等文件不是项目自带清单，也不会凭空生成；它们来自这份完整清单。优先覆盖：

- 注解 MyBatis 与 Mapper XML；
- Maven 单模块与多模块；
- 小、中、大型仓库；
- Spring MVC、内部框架以及已知少量非 Java 仓库。

不要把密码、Token 或私钥写入 YAML。完成清单后，在 `.192` 的 `/opt/stellawiki` 生成三个批次文件：

```bash
cd /opt/stellawiki
bash scripts/m5/00-split-repositories.sh m5-repositories.yaml
ls -l m5-batch-01.yaml m5-batch-02.yaml m5-batch-03.yaml
```

脚本会自动选择能够导入 PyYAML 的 `python3`；若自建 Python 没有该包，但 `/usr/bin/python3` 已通过 `dnf install python3-pyyaml` 安装，则自动使用 `/usr/bin/python3`。它会同时验证总数、仓库名唯一性和 SSH URL，并输出：

```text
PASS m5-batch-01.yaml repositories=5
PASS m5-batch-02.yaml repositories=10
PASS m5-batch-03.yaml repositories=15
```

最后一项会随总仓库数变化为 15～25。三个文件权限均为 `0600`。

## 6. 分三批提交和观察

确认上一节已经生成三个批次文件后，再提交第一批 5 个：

```bash
cd /opt/stellawiki
install -d -m 0700 m5-runs
bash scripts/m5/01-batch-submit.sh \
  m5-batch-01.yaml \
  m5-runs/batch-01.json
bash scripts/m5/02-batch-watch.sh \
  m5-runs/batch-01.json \
  14400
```

`01-batch-submit.sh` 会保存本批 task ID 清单并设为 `0600`；`02-batch-watch.sh` 每 30 秒输出 queued/running/succeeded/failed，默认等待 4 小时。任何任务失败时脚本立即打印 task、仓库和短错误摘要并退出。

第一批全部成功后，查看 Worker 资源和模型统计，再提交第二批：

```bash
kubectl -n stellawiki top pod 2>/dev/null || true
kubectl -n stellawiki logs \
  -l app=stellawiki-worker \
  --all-containers=true \
  --prefix=true \
  --tail=120
curl --fail --silent --show-error \
  'http://12.103.47.193:30800/api/v1/model-calls?limit=100' \
  | python3 -m json.tool > m5-runs/model-calls-after-batch-01.json

bash scripts/m5/01-batch-submit.sh \
  m5-batch-02.yaml \
  m5-runs/batch-02.json
bash scripts/m5/02-batch-watch.sh m5-runs/batch-02.json 28800
```

第二批没有持续内存压力、模型服务限流或大量失败后，再提交剩余仓库：

```bash
bash scripts/m5/01-batch-submit.sh \
  m5-batch-03.yaml \
  m5-runs/batch-03.json
bash scripts/m5/02-batch-watch.sh m5-runs/batch-03.json 43200
```

当前固定 2 个 Worker，每个 Worker `prefetch_count=1`，因此最多同时扫描 2 个仓库。同一个仓库任务仍由单个 Worker 完整处理，不会拆成两个进程。批次中通常会看到 2 个 `running`，其余保持 `queued`；当一个任务结束后，该 Worker 再领取下一项。若单任务失败，先用 M2/M4 状态和双 Worker 日志命令定位，不要直接重复提交整个批次。

### 6.1 `.7` 单独复测原任务 42 对应仓库

原任务 42 已经是 `failed 3/3` 的终态，不能也不应把同一数据库行改回 `queued`。部署 `.7` 后，从第三批清单只提取它对应的仓库并新建任务；这样不会重复扫描其余 24 个成功仓库，也保留原任务 42 作为故障证据。以下示例使用原仓库名 `batch3-java-10`，如内网实际名称不同，只修改 `target_name`：

```bash
cd /opt/stellawiki
/usr/bin/python3 - m5-batch-03.yaml m5-retry-task42.yaml <<'PY'
import sys
import yaml

source, output = sys.argv[1:]
target_name = 'batch3-java-10'
document = yaml.safe_load(open(source, encoding='utf-8'))
matches = [item for item in document['repositories'] if item['name'] == target_name]
assert len(matches) == 1, f'expected one {target_name!r}, got {len(matches)}'
with open(output, 'w', encoding='utf-8') as stream:
    yaml.safe_dump({'repositories': matches}, stream, allow_unicode=True, sort_keys=False)
print(f'PASS repository={target_name} output={output}')
PY
chmod 600 m5-retry-task42.yaml
sed -n '1,20p' m5-retry-task42.yaml
```

提交前记录 `.7` 部署完成后的 Worker 重启基线：

```bash
kubectl -n stellawiki get pods \
  -l app=stellawiki-worker \
  -o custom-columns='NAME:.metadata.name,READY:.status.containerStatuses[0].ready,RESTARTS:.status.containerStatuses[0].restartCount,IMAGE:.spec.containers[0].image'
```

提交这一个仓库。脚本打印的新编号才是本次验证的 `NEW_TASK_ID`，不是 42：

```bash
M2_TIMEOUT_SECONDS=14400 \
  bash scripts/m2/01-small-repo.sh m5-retry-task42.yaml
```

如果需要在另一个终端观察，执行：

```bash
POD_NAME="$(kubectl -n stellawiki get pod \
  -l app=stellawiki-worker \
  --field-selector=status.phase=Running \
  -o jsonpath='{.items[0].metadata.name}')"
kubectl -n stellawiki exec "$POD_NAME" -- \
  python -m stellawiki.task_status --id NEW_TASK_ID --json \
  | /usr/bin/python3 -m json.tool
kubectl -n stellawiki logs \
  -l app=stellawiki-worker \
  --all-containers=true \
  --prefix=true \
  --since=4h \
  | tee m5-runs/task42-retry-worker.log
```

验收结果应满足：

1. 新任务最终为 `succeeded`、`attempts=1`、含分支和 40 位 Commit；运行期间 `error_summary` 为空，不再显示旧任务 42 的错误；
2. Worker Pod 的 `RESTARTS` 与提交前基线相同；
3. 日志可出现单次 `heartbeat failed; retrying` 或模型 `ReadTimeout`，但随后任务继续运行；不能再次出现由心跳协程异常导致的 Worker 退出；
4. 如果确实发生模型重试，模型调用监控会如实出现一条 `failed/ReadTimeout` 和后续 `succeeded`，这是两次真实请求，不应合并计数；
5. 原任务 42 保持 `failed 3/3`，新任务拥有新的 task ID，两者历史互不覆盖。

## 7. 批量试扫结果留档

完成三批后保留任务和模型统计。以下文件含内部仓库名和错误摘要，只保留在内网：

```bash
curl --fail --silent --show-error \
  'http://12.103.47.193:30800/api/v1/tasks?limit=500' \
  | python3 -m json.tool > m5-runs/tasks-final.json
curl --fail --silent --show-error \
  'http://12.103.47.193:30800/api/v1/model-calls?limit=500' \
  | python3 -m json.tool > m5-runs/model-calls-final.json
chmod 600 m5-runs/*.json
```

人工抽检至少 5 个仓库：注解 SQL、XML SQL、多模块、大型仓库和一种不同技术栈各一个。每个仓库至少检查仓库摘要、一个模块、一个接口/组件、一条数据或调用关系及其源码证据。

## 8. M5 通过标准

以下条件全部满足后，M5 按试运行标准通过：

1. `.7` API、Web 各 1 个 Pod、Worker 2 个 Pod，合计 4 个 Pod 均为 `Running/Ready`，`/ready` 正常；
2. 浏览器可使用总览、知识仓库、扫描任务和模型监控，按钮与查询可交互；
3. `03-portal-check.sh` 输出 `PASS`，Wiki 六类视图和混合检索符合预期；
4. `.7` 后的新扫描或语义查询能在模型监控页看到阶段、模型、次数、输入规模、耗时和状态；
5. 30～40 个仓库分批提交，最终成功率与失败原因完成留档；首轮允许个别仓库因超出已声明解析边界失败，但必须有明确错误摘要，不能静默丢失任务；
6. 至少 5 个代表性仓库人工抽检未发现无证据的关键结论；
7. API/Worker/Web 日志和留档中未出现模型密钥、SSH 私钥或数据库密码。

通过 M5 后，30～40 仓库数据将作为下一轮增量扫描、缓存、并发、跨仓库关系和完整调用链可视化的量化基线。
