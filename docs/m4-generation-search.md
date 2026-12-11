# M4 知识生成、索引、原子发布与检索

M4 把 M3 的确定性事实转换为可检索知识：组件、HTTP 接口、关系和 SQL 各自形成事实文档；模型基于这些事实生成模块摘要和仓库摘要；所有文档分批调用 `Qwen3-Embedding-0.6B` 生成 1024 维向量。文档、证据、向量、模型元数据和 Commit 一并计算 SHA-256。

Worker 先创建 `building` 快照，写入并核对全部文档，然后在一个 PostgreSQL 事务内完成任务、归档旧快照并发布新快照。任何生成、向量化、写库或租约检查失败都会回滚，API 只读取 `published` 快照，因此失败扫描不会污染在线检索。

当前边界：摘要只使用 M3 结构化事实，不读取整库源码直接猜测；支持关键词、语义和 RRF 混合检索。生产权限过滤、增量文件级重建、跨仓库调用链和 Wiki 页面属于后续阶段。

## 1. 外网源码自检

在包含运行依赖的开发环境执行完整测试：

```bash
cd /path/to/StellaWiki/backend
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

当前应运行 23 项测试并显示 `OK`。再执行语法编译检查：

```bash
PYTHONPATH=src python3 -m compileall -q src tests
```

控制节点 `.192` 的系统 Python 不必为了这一步安装 FastAPI、httpx、asyncpg 或 pgvector；完整测试已在外网构建环境完成，运行依赖随镜像交付。

## 2. 构建并核验 `0.1.0-test.5` 镜像包

M4 只修改后端，复用已验收的 `.4` 后端依赖层与 Web 镜像可以避免重复下载。外网 amd64 构建环境执行：

```bash
cd /path/to/StellaWiki
BACKEND_BASE_IMAGE=stellawiki/stellawiki-api:0.1.0-test.4 \
WEB_BASE_IMAGE=stellawiki/stellawiki-web:0.1.0-test.4 \
  bash scripts/build/build-and-save-images.sh \
  0.1.0-test.5 \
  stellawiki-app-images-0.1.0-test.5-amd64.tar
sha256sum -c stellawiki-app-images-0.1.0-test.5-amd64.tar.sha256
```

若使用 Windows 上现有的 Ubuntu WSL，保持 Docker Desktop 关闭，执行：

```powershell
wsl -d Ubuntu -- bash -lc "cd /mnt/c/Users/16547/Documents/Codex/2026-09-10/w/outputs/StellaWiki && BACKEND_BASE_IMAGE=stellawiki/stellawiki-api:0.1.0-test.4 WEB_BASE_IMAGE=stellawiki/stellawiki-web:0.1.0-test.4 bash scripts/build/build-and-save-images.sh 0.1.0-test.5 stellawiki-app-images-0.1.0-test.5-amd64.tar"
wsl -d Ubuntu -- bash -lc "cd /mnt/c/Users/16547/Documents/Codex/2026-09-10/w/outputs/StellaWiki && sha256sum -c stellawiki-app-images-0.1.0-test.5-amd64.tar.sha256"
```

送入内网的资源共三项：完整同版 StellaWiki 项目、`.tar`、`.tar.sha256`。不要只替换脚本而保留旧后端源码。

本次已生成制品：

```text
stellawiki-app-images-0.1.0-test.5-amd64.tar
SHA-256: 3121363d00c33a2a4b9e518930070df5e41fd7ad9e2f5bb93e3c180676540251
```

## 3. `.193` 导入并推送制品库

把镜像包放到 `/opt/stellawiki-offline/app/`，同版项目放到 `/opt/stellawiki`。在工作节点 `.193` 执行：

```bash
cd /opt/stellawiki
sha256sum -c /opt/stellawiki-offline/app/stellawiki-app-images-0.1.0-test.5-amd64.tar.sha256
bash scripts/k8s/import-stellawiki-images.sh --apply \
  /opt/stellawiki-offline/app/stellawiki-app-images-0.1.0-test.5-amd64.tar \
  0.1.0-test.5
bash scripts/k8s/push-stellawiki-images.sh --apply \
  deployment/kubernetes/registry-push.env \
  0.1.0-test.5
```

当前测试环境固定使用前缀 `arti.nb.cn:80/public-project/fenjin-situat/213734-stella-wiki`，后续无需重复记录；只有制品库项目迁移时才以推送脚本的新输出为准。导入校验必须看到 API、Worker、Web 三个 `.5` 镜像。

## 4. `.192` 部署并检查运行配置

确认 `deployment/kubernetes/stellawiki-secrets.env` 中已有真实 `MODEL_API_KEY`，不要把值输出到屏幕：

```bash
cd /opt/stellawiki
grep -q '^MODEL_API_KEY=.' deployment/kubernetes/stellawiki-secrets.env \
  && echo 'MODEL_API_KEY configured'
```

用上一步的真实前缀替换示例：

```bash
bash scripts/k8s/deploy-stellawiki.sh --apply \
  'arti.nb.cn:80/public-project/fenjin-situat/213734-stella-wiki' \
  0.1.0-test.5 \
  deployment/kubernetes/stellawiki-secrets.env \
  deployment/kubernetes/stellawiki-app.yaml
kubectl -n stellawiki rollout status deployment/stellawiki-api --timeout=300s
kubectl -n stellawiki rollout status deployment/stellawiki-worker --timeout=300s
kubectl -n stellawiki get pods -o wide
```

配置项应为 Chat 模型、Embedding 模型、1024 维和批次 16：

```bash
kubectl -n stellawiki get configmap stellawiki-config \
  -o jsonpath='{.data.CHAT_MODEL}{"\n"}{.data.EMBEDDING_MODEL}{"\n"}{.data.EMBEDDING_DIMENSIONS}{"\n"}{.data.EMBEDDING_BATCH_SIZE}{"\n"}'
```

预期依次为 `Qwen3.6-27B-ascend`、`Qwen3-Embedding-0.6B`、`1024`、`16`。检查 API 和 Worker 日志，不能出现密钥：

```bash
kubectl -n stellawiki logs deployment/stellawiki-api --tail=80
kubectl -n stellawiki logs deployment/stellawiki-worker --tail=80
```

此前 Git 域名使用过临时 `hostAliases` 的环境，部署会重建 Worker Pod；再次执行 M2 已验证的 DNS/`hostAliases` 检查和补丁后再试扫。

## 5. 提交 M4 新任务

`.4` 创建的旧任务只有 M3 画像，不会自动生成快照。部署 `.5` 后必须重新导入一个已通过 M3 的仓库。示例 `m4-java-repo.yaml`：

```yaml
repositories:
  - name: m4-java-repo
    ssh_url: ssh://git@dev.nbcb.com:30004/真实组织/真实仓库.git
```

提交并等待。M4 每次都会比 M3 慢，因为 M3 不调用模型，而 M4 还要串行生成模块/仓库摘要并批量生成向量；“首次”不是特殊的全量模式，只是还可能叠加模型服务冷启动、首次连接和数据库对象初始化。建议给 30 分钟：

```bash
cd /opt/stellawiki
M2_TIMEOUT_SECONDS=1800 \
  bash scripts/m2/01-small-repo.sh m4-java-repo.yaml
```

记下输出的 `task=数字`。若失败，先看无敏感信息的状态与 Worker 尾部日志：

```bash
POD_NAME="$(kubectl -n stellawiki get pod \
  -l app=stellawiki-worker \
  -o jsonpath='{.items[0].metadata.name}')"
kubectl -n stellawiki exec "$POD_NAME" -- \
  python -m stellawiki.task_status --limit 20
kubectl -n stellawiki logs "$POD_NAME" --tail=120
```

`chat model request failed` 表示摘要接口不可用；`embedding model request failed` 表示向量接口、模型名或维度不匹配；这两类失败都不会发布半成品快照。

## 6. 自动验收知识快照

把任务编号代入：

```bash
bash scripts/m4/01-snapshot-check.sh M4_TASK_ID
```

脚本要求：任务成功、Commit 为 40 位、快照为 `published`、解析版本为 `m4-v1`、校验和为 64 位 SHA-256、向量维度为 1024，并且声明文档数与实际写入数一致。输出 `PASS` 后记录 `repository_id`；如需查看，可执行：

```bash
POD_NAME="$(kubectl -n stellawiki get pod \
  -l app=stellawiki-worker \
  -o jsonpath='{.items[0].metadata.name}')"
kubectl -n stellawiki exec "$POD_NAME" -- \
  python -m stellawiki.snapshot_report M4_TASK_ID
```

查看当前任务完整的已发布知识 JSON，执行：

```bash
cd /opt/stellawiki
bash scripts/m4/03-export-published-json.sh \
  M4_TASK_ID \
  m4-task-M4_TASK_ID-published.json
chmod 600 m4-task-M4_TASK_ID-published.json
python3 -m json.tool m4-task-M4_TASK_ID-published.json | less
```

默认导出快照元数据以及所有文档的 `kind`、`stable_key`、`title`、`content` 和源码证据，不包含每篇文档的 1024 维向量，因此适合人工抽检和挑选关键词。文件包含内部类名、接口、SQL、表名和摘要，不要带出内网。

只有确实需要核对原始向量时才增加参数；文件会明显变大：

```bash
bash scripts/m4/03-export-published-json.sh \
  M4_TASK_ID \
  m4-task-M4_TASK_ID-published-with-vectors.json \
  --include-embeddings
```

`snapshot_report` 只是快照状态和计数摘要；`03-export-published-json.sh` 才是完整知识文档导出。两者不要混淆。

## 7. 自动验收关键词、语义和混合检索

三种检索模式的边界如下：

| 模式 | 是否调用模型 | 当前实现 | 适合输入 |
|---|---:|---|---|
| `keyword` | 否 | PostgreSQL 对标题和正文做不区分大小写的**完整连续子串**匹配 | `IssueMapper`、`/api/issues`、`is_issue` 等源码中确实存在的名称 |
| `semantic` | 是，1 次 Embedding | 将问题转为向量，再按余弦相似度检索 | “哪个模块负责问题查询”一类自然语言问题、同义表达 |
| `hybrid` | 是，1 次 Embedding | 分别执行关键词和语义检索，再用 RRF 融合两个排名 | 默认交互模式；精确名称和自然语言兼顾 |

因此，自然语言整句在 `keyword` 中返回空结果是当前预期行为，并不表示索引失败。`hybrid` 在关键词结果为空时仍可由语义结果命中。若一个从已发布 JSON 标题中逐字复制的类名、接口路径或表名仍查不到，才应视为关键词检索异常。

从 M3 人工抽检结果中选择一个确定存在的控制器全限定名、接口路径或表名作为精确关键词，再准备一个自然语言问题。用上一步报告中的真实仓库编号限制范围：

```bash
bash scripts/m4/02-search-check.sh \
  'IssueMapper' \
  REPOSITORY_ID \
  '哪个模块负责问题查询'
```

脚本使用第一个参数验收 `keyword`，使用第三个参数验收 `semantic` 和 `hybrid`；每种都必须返回至少一条带快照编号和校验和的结果。省略第三个参数时三种模式仍共用第一个查询。也可以直接查看混合检索 JSON：

```bash
curl --fail --silent --show-error --get \
  'http://12.103.47.193:30800/api/v1/search' \
  --data-urlencode 'q=哪个模块负责问题查询' \
  --data-urlencode 'mode=hybrid' \
  --data-urlencode 'repository_id=REPOSITORY_ID' \
  --data-urlencode 'limit=5' \
  | python3 -m json.tool
```

人工核对首批结果的标题、摘要和 `evidence.path/line_start` 是否与 M3 事实一致。语义结果可以不是字符串精确命中，但不得来自其他仓库（指定仓库编号时），也不得出现未发布快照。

## 8. M4 通过标准

以下条件全部满足后，M4 才按试运行标准通过：

1. `.5` 三个 Pod 为 `Running` 且 API `/ready` 正常；
2. 一个真实 M3 仓库的新任务 `succeeded`；
3. `01-snapshot-check.sh` 输出 `PASS`，文档计数一致且校验和合法；
4. `02-search-check.sh` 的关键词、语义、混合三种模式均输出 `PASS`；
5. 人工抽检模块摘要、仓库摘要和至少三条事实结果，未发现脱离证据的关键结论；
6. Worker 日志无 API Key、SSH 私钥或数据库密码。

失败任务保持旧快照在线和同事务发布由自动测试覆盖；如需进一步做内网故障注入，可在非生产测试时临时使用错误模型名创建一次任务，并确认旧任务的检索结果仍可用。该故障注入不是首轮 M4 的阻塞项。
