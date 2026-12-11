# M8 跨仓库调用链

M8 在 M7 已发布的版本化知识快照之上增加确定性跨仓库关系解析。首版覆盖：

- OpenFeign 调用端 → Spring MVC 提供端；
- Dubbo `@DubboReference/@Reference` 调用端 → `@DubboService/@Service` 提供端；
- Kafka、RocketMQ 生产端 → 消费端。

解析过程不调用大模型。每条边保存调用与提供双方的仓库、快照、Commit、符号、源码文件和行号。动态 URL、没有默认值的占位符服务名、运行时路由、泛化 Dubbo 调用和配置中心覆写不会被强行连接，而是保留为未解析项。形如 `${配置键:默认服务名}` 的 Feign 服务名会用默认值参与匹配，但因为配置中心可能覆盖该值，只标为中置信度 `candidate`，并保留原始占位符作为证据。

## 1. 匹配语义

| 协议 | 调用端事实 | 提供端事实 | 匹配键 | 状态 |
|---|---|---|---|---|
| HTTP | `@FeignClient` + 方法 Mapping | `spring.application.name` + Controller Mapping | 服务名、HTTP 方法、规范化路径 | 显式服务名唯一匹配为 `confirmed`；`${key:default}` 的默认服务名或仅仓库名匹配为 `candidate` |
| Dubbo | `@DubboReference/@Reference` 字段接口 | `@DubboService/@Service` 实现接口 | 接口全限定名、group、version | group/version 唯一匹配为 `confirmed`；只按唯一接口匹配为 `candidate`；多提供端为 `ambiguous` |
| Kafka/RocketMQ | 直接字面量发送 Topic | Listener Topic | broker + Topic | Topic 的每个消费端均为 `confirmed`（允许扇出） |

`unresolved` 表示已提取调用端证据，但当前已发布快照中没有可靠提供端。`ambiguous` 不会自动选择其中一个目标。

仓库发布时只重写变更仓库自身以及以该仓库为目标的上游边；不会重新 clone、解析或调用其他仓库的模型。图更新使用 PostgreSQL 事务级 advisory lock 串行化，因此两个 Worker 同时发布调用方和提供方时，最后一次发布仍能看到完整图。

生成兼容版本为 `m8-v2`。`m8-v2` 修复了业务类注入 `@FeignClient` 接口时关系解析抛出 `KeyError: remote-client` 的问题。升级后需要让两组调用方与提供方各扫描一次，旧的 M7/M8-v1 快照不会被误复用。

## 2. 模型调用次数

| 场景 | Chat | Embedding | 跨仓解析模型调用 |
|---|---:|---:|---:|
| 首次 M8 扫描单个仓库 | 每个变化模块最多 1 次，仓库最多 1 次 | 新增/变化知识文档按批次调用 | 0 |
| 相同 Commit 再扫 | 0 | 0 | 0 |
| 某仓库增量 Commit | 仅变化模块及必要仓库摘要 | 仅变化文档 | 0 |
| 另一个仓库发布导致边从 unresolved 变为 confirmed | 0 | 0 | 0 |

`remote-call`、`rpc-endpoint`、`message-endpoint` 是新的事实知识文档，首次建立 M8 基线时会参与 Embedding；跨仓边本身不发给模型。

## 3. 本地回归

```bash
cd /mnt/c/Users/16547/Documents/Codex/2026-09-10/w/outputs/StellaWiki
PYTHONPATH=backend/src python3 -m unittest discover -s backend/tests -v

cd web
npm run build
```

通过标准：47 项后端测试通过，Next.js production build 通过。

## 4. 外网制品

版本：`0.1.0-test.15`

```text
stellawiki-app-images-0.1.0-test.15-amd64.tar
大小: 194985984 bytes
SHA-256: 046a0ad63f8d798e8e6f338c60ddc6104ff4ea8eb78327569155131321e4ae3e

stellawiki-source-0.1.0-test.15.tar.gz
SHA-256: 构建文档最终版本后以同目录 .sha256 文件为准
```

```bash
cd /mnt/c/Users/16547/Documents/Codex/2026-09-10/w/outputs/StellaWiki

bash scripts/build/build-and-save-images.sh \
  0.1.0-test.15 \
  stellawiki-app-images-0.1.0-test.15-amd64.tar

bash scripts/build/package-source.sh 0.1.0-test.15

sha256sum -c stellawiki-app-images-0.1.0-test.15-amd64.tar.sha256
sha256sum -c stellawiki-source-0.1.0-test.15.tar.gz.sha256
```

实际 SHA-256 在制品构建完成后以同目录 `.sha256` 文件为准，不手工抄写替代校验文件。

## 5. 上传并更新精简源码

把源码包及 `.sha256` 分别上传到 `.192`、`.193`：

```text
/opt/stellawiki-offline/source/stellawiki-source-0.1.0-test.15.tar.gz
/opt/stellawiki-offline/source/stellawiki-source-0.1.0-test.15.tar.gz.sha256
```

把镜像包及 `.sha256` 上传到 `.193`：

```text
/opt/stellawiki-offline/app/stellawiki-app-images-0.1.0-test.15-amd64.tar
/opt/stellawiki-offline/app/stellawiki-app-images-0.1.0-test.15-amd64.tar.sha256
```

在 `.192` 和 `.193` 分别执行：

```bash
install -d -m 0755 /opt/stellawiki-offline/source
cd /opt/stellawiki-offline/source
sha256sum -c stellawiki-source-0.1.0-test.15.tar.gz.sha256

STELLA_STAGE="$(mktemp -d /opt/stellawiki-source.XXXXXX)"
tar -xzf stellawiki-source-0.1.0-test.15.tar.gz -C "$STELLA_STAGE"

test -f "$STELLA_STAGE/StellaWiki/backend/src/stellawiki/cross_repository.py"
test -f "$STELLA_STAGE/StellaWiki/backend/src/stellawiki/cross_repository_report.py"
test -f "$STELLA_STAGE/StellaWiki/scripts/m8/01-cross-repository-check.sh"

install -d -m 0755 /opt/stellawiki
\cp -a -f -- "$STELLA_STAGE/StellaWiki/." /opt/stellawiki/
rm -rf -- "$STELLA_STAGE"
```

`.192` 只复核本机 Secret，不从源码包覆盖：

```bash
test -s /opt/stellawiki/deployment/kubernetes/stellawiki-secrets.env
chmod 0600 /opt/stellawiki/deployment/kubernetes/stellawiki-secrets.env
```

`.193` 复核本机镜像仓库配置：

```bash
test -s /opt/stellawiki/deployment/kubernetes/registry-push.env
chmod 0600 /opt/stellawiki/deployment/kubernetes/registry-push.env
```

## 6. `.193` 导入并推送镜像

```bash
cd /opt/stellawiki
sha256sum -c \
  /opt/stellawiki-offline/app/stellawiki-app-images-0.1.0-test.15-amd64.tar.sha256

bash scripts/k8s/import-stellawiki-images.sh --apply \
  /opt/stellawiki-offline/app/stellawiki-app-images-0.1.0-test.15-amd64.tar \
  0.1.0-test.15

bash scripts/k8s/push-stellawiki-images.sh --apply \
  deployment/kubernetes/registry-push.env \
  0.1.0-test.15
```

镜像前缀固定为：

```text
arti.nb.cn:80/public-project/fenjin-situat/213734-stella-wiki
```

## 7. `.192` 部署

```bash
cd /opt/stellawiki
bash scripts/k8s/deploy-stellawiki.sh --apply \
  'arti.nb.cn:80/public-project/fenjin-situat/213734-stella-wiki' \
  0.1.0-test.15 \
  deployment/kubernetes/stellawiki-secrets.env \
  deployment/kubernetes/stellawiki-app.yaml

kubectl -n stellawiki rollout status deployment/stellawiki-api --timeout=300s
kubectl -n stellawiki rollout status deployment/stellawiki-worker --timeout=300s
kubectl -n stellawiki rollout status deployment/stellawiki-web --timeout=300s
kubectl -n stellawiki get deployment,pod -o wide
```

API/Worker 启动时会幂等创建 `cross_repository_calls` 表和索引，无需手工执行 DDL。

## 8. 用两组真实仓库扫描

使用四个你熟悉的仓库：一组 Dubbo 调用方/提供方，一组 Feign 调用方/Spring MVC 提供方。每个仓库一个导入文件，避免混淆任务 ID：

```bash
cd /opt/stellawiki
vi m8-dubbo-provider.yaml
```

```yaml
repositories:
  - name: 替换为提供方仓库名
    ssh_url: ssh://git@替换为主机和端口/替换为提供方路径.git
```

```bash
vi m8-dubbo-caller.yaml
```

```yaml
repositories:
  - name: 替换为调用方仓库名
    ssh_url: ssh://git@替换为主机和端口/替换为调用方路径.git
```

提交并记录任务 ID：

```bash
M2_TIMEOUT_SECONDS=14400 bash scripts/m2/01-small-repo.sh \
  m8-dubbo-provider.yaml | tee m8-provider.log
PROVIDER_TASK_ID="$(sed -n 's/^task=\([0-9][0-9]*\);.*/\1/p' m8-provider.log | tail -1)"

M2_TIMEOUT_SECONDS=14400 bash scripts/m2/01-small-repo.sh \
  m8-dubbo-caller.yaml | tee m8-caller.log
CALLER_TASK_ID="$(sed -n 's/^task=\([0-9][0-9]*\);.*/\1/p' m8-caller.log | tail -1)"

test -n "$PROVIDER_TASK_ID"
test -n "$CALLER_TASK_ID"
echo "CALLER_TASK_ID=$CALLER_TASK_ID PROVIDER_TASK_ID=$PROVIDER_TASK_ID"
```

继续创建 Feign 组：

```bash
vi m8-feign-provider.yaml
```

```yaml
repositories:
  - name: 替换为Spring MVC提供方仓库名
    ssh_url: ssh://git@替换为主机和端口/替换为提供方路径.git
```

```bash
vi m8-feign-caller.yaml
```

```yaml
repositories:
  - name: 替换为Feign调用方仓库名
    ssh_url: ssh://git@替换为主机和端口/替换为调用方路径.git
```

```bash
M2_TIMEOUT_SECONDS=14400 bash scripts/m2/01-small-repo.sh \
  m8-feign-provider.yaml | tee m8-feign-provider.log
FEIGN_PROVIDER_TASK_ID="$(sed -n 's/^task=\([0-9][0-9]*\);.*/\1/p' m8-feign-provider.log | tail -1)"

M2_TIMEOUT_SECONDS=14400 bash scripts/m2/01-small-repo.sh \
  m8-feign-caller.yaml | tee m8-feign-caller.log
FEIGN_CALLER_TASK_ID="$(sed -n 's/^task=\([0-9][0-9]*\);.*/\1/p' m8-feign-caller.log | tail -1)"

test -n "$FEIGN_PROVIDER_TASK_ID"
test -n "$FEIGN_CALLER_TASK_ID"
echo "FEIGN_CALLER_TASK_ID=$FEIGN_CALLER_TASK_ID FEIGN_PROVIDER_TASK_ID=$FEIGN_PROVIDER_TASK_ID"
```

四个仓库可以并发提交；图刷新已经处理双 Worker 并发发布。如果仓库很大，每个等待命令仍保留 14400 秒总上限。

### 8.1 从 `0.1.0-test.12` 的 Feign `KeyError` 恢复

`0.1.0-test.12` 在业务类注入 `@FeignClient` 接口时，会在静态关系解析阶段抛出
`KeyError: 'remote-client'`。该阶段位于模型调用之前，因此失败任务没有模型调用记录是符合该缺陷特征的，
不表示模型服务不可用。

如果仍在 `.12`，部署 `0.1.0-test.15` 后重新执行本节四个导入命令，生成新的任务 ID。因为解析器
版本已升级为 `m8-v2`，Dubbo 组也应重新扫描，从而确保最终验收的四份快照处于同一兼容版本。
不要继续使用 `.12` 产生的失败任务 ID 运行 M8 门禁脚本。

如果已完成 `.14` 的四库扫描，升级到 `.15` 后只需重新提交两个 Feign 仓库。相同 Commit 会走
`scan_mode=unchanged`，不会调用 Chat 或 Embedding；Worker 会复用原快照并用新规则刷新跨仓图。
请记录这两个新任务 ID，再执行第 9 节 HTTP 门禁。Dubbo 组无须重新扫描，可继续使用原任务 ID。

可以先确认新 Worker 版本及新任务状态：

```bash
kubectl -n stellawiki get deployment stellawiki-worker \
  -o jsonpath='{.spec.template.spec.containers[0].image}{"\n"}'

POD_NAME="$(kubectl -n stellawiki get pod -l app=stellawiki-worker \
  --field-selector=status.phase=Running \
  -o jsonpath='{.items[0].metadata.name}')"

kubectl -n stellawiki exec "$POD_NAME" -- \
  python -m stellawiki.task_status --limit 20
```

镜像应以 `:0.1.0-test.15` 结尾。任务成功后再执行第 9 节验收。

## 9. 自动与人工验收

自动门禁：

```bash
cd /opt/stellawiki
bash scripts/m8/01-cross-repository-check.sh \
  "$CALLER_TASK_ID" "$PROVIDER_TASK_ID" dubbo \
  | tee m8-dubbo-check.log

bash scripts/m8/01-cross-repository-check.sh \
  "$FEIGN_CALLER_TASK_ID" "$FEIGN_PROVIDER_TASK_ID" http \
  | tee m8-feign-check.log
```

预期：

```text
PASS protocol=dubbo ... confirmed=N candidate=0 total=N model_calls=0
PASS protocol=http ... confirmed=0 candidate=N total=N model_calls=0
```

对于图片所示 `${feignclient.name.bcpp:bcpp-main-service}` 场景，HTTP 结果预期为
`candidate=N`：它已同时匹配默认服务名、HTTP 方法和 Controller 路径，但运行时配置仍可能覆盖默认值。
原始 `${...}` 会继续保存在 `target`，`match_rule` 为
`feign-spring-route:spring-application-name:placeholder-default`。人工确认内网配置未覆盖或覆盖值仍为
`bcpp-main-service` 后，即可把这些候选关系作为本轮验收通过；系统不会伪装成高置信 `confirmed`。

若 HTTP 门禁仍未通过，`.15` 会在异常前输出一行 `DIAGNOSTIC` JSON。重点查看：

- `caller_remote_call_count=0`：调用仓库尚未提取到 Feign 方法，常见于注解参数使用 Java 常量或接口继承；
- `provider_service_identity_count=0`：提供方未提取到字面量 `spring.application.name`；
- `provider_http_endpoint_count=0`：提供方未提取到 Spring MVC Mapping；
- `unresolved_calls` 非空：已经识别调用端，但服务名、HTTP 方法或规范化路径没有同时匹配；
- `reverse_edges>0`：调用方和提供方任务 ID 传反。

把完整 `DIAGNOSTIC` 行保存到 `m8-feign-check.log`，即可针对真实代码结构补充解析规则，且不会输出源码正文或凭据。

查看 API：

```bash
CALLER_REPOSITORY_ID="$(kubectl -n stellawiki exec \
  "$(kubectl -n stellawiki get pod -l app=stellawiki-worker -o jsonpath='{.items[0].metadata.name}')" -- \
  python -m stellawiki.task_status --id "$CALLER_TASK_ID" --json \
  | /usr/bin/python3 -c 'import json,sys; print(json.load(sys.stdin)["repository_id"])')"

curl -fsS \
  "http://12.103.47.193:30800/api/v1/call-chains?repository_id=$CALLER_REPOSITORY_ID&limit=100" \
  | /usr/bin/python3 -m json.tool
```

门户打开 `http://12.103.47.193:30080/`，进入“跨仓链路”，抽检：

1. 调用仓库和目标仓库正确；
2. Dubbo 接口、group、version 与源码一致；Feign 服务名、HTTP 方法、路径与 Controller 一致；
3. 两边 Commit 均是当前发布的 40 位 Commit；
4. 调用端、提供端源码路径和行号可以定位；
5. 缺 group/version 的唯一接口显示 `candidate`，多个实现显示 `ambiguous`，不要把它们当作高置信确认边。

DBeaver 可用：

```sql
SELECT protocol, match_status, confidence, caller_symbol, callee_symbol,
       operation_key, match_rule, caller_evidence, callee_evidence
FROM cross_repository_calls
ORDER BY id DESC;
```

扫描任务页面从 `.14` 开始显示“扫描开始时间”“最终更新时间”和“扫描耗时”。`started_at` 在任务首次
被 Worker 领取时持久化，重试不会覆盖，因此耗时包含该任务的重试全过程；历史任务无法还原准确的
领取时间，会显示 `—`。API 同时返回 `started_at`、`updated_at` 和 `duration_seconds`。

## 10. 增量验证与 M8 通过标准

在 Dubbo 提供方测试分支只修改一个实现或 group/version，或在 Feign 提供方修改一条 Controller 路由；提交并再次扫描对应提供方。验证：

```sql
SELECT t.id, t.scan_mode, t.reuse_stats, s.parser_version
FROM scan_tasks t
LEFT JOIN knowledge_snapshots s ON s.task_id = t.id
ORDER BY t.id DESC
LIMIT 5;
```

M8 通过标准：

- 两组共四个真实仓库的 M8 快照均成功发布，`parser_version=m8-v2`；
- 至少一条 Dubbo 跨仓边为 `confirmed`，且双端源码证据、仓库和 Commit 正确；
- 至少一条 Feign→Spring MVC 跨仓边为 `confirmed`；若目标来自 `${key:default}`，允许为 `candidate`，但必须人工确认当前运行配置、HTTP 方法、规范化路径和双端证据正确；
- 变更提供方后，旧提供方快照对应边消失，新 Commit 边出现；
- 无证据或多候选场景不被强行标记为 `confirmed`；
- `cross-repository-resolution` 模型调用数为 0；
- 门户的确认、候选/冲突、未解析数量与数据库一致；
- 原有 M7 大仓摘要回归仍通过，双 Worker 保持 2 个副本。

Kafka、RocketMQ 可使用同一个脚本，把第三个参数改为 `kafka` 或 `rocketmq` 追加验收。
