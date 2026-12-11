# M6 增量扫描、内容缓存与模型调用削减

M6 在 M5 的 30～40 仓库全量扫描基线上增加两级复用：默认分支 Commit 未变化时直接复用当前已发布快照；Commit 变化时，以确定性事实和文档内容的 SHA-256 指纹为依据，只重新生成受影响摘要、只重新计算变化文档的 Embedding。M4 的原子发布语义保持不变，增量任务失败不会覆盖上一成功快照。

## 1. 行为边界

任务会记录以下三种 `scan_mode`：

| 模式 | 条件 | Chat 调用 | Embedding 调用 | 发布行为 |
|---|---|---:|---:|---|
| `full` | 没有兼容的 M6 缓存 | `N + 1` | `ceil(D / 16)` | 发布新快照 |
| `unchanged` | Commit、解析器和模型配置均与已发布快照相同 | 0 | 0 | 保持并复用现有快照 |
| `incremental` | Commit 变化且存在兼容的 M6 快照 | 仅变化摘要 | 仅变化文档 | 校验后原子发布新快照 |

缓存兼容键包含解析器版本、Chat 模型、Embedding 模型和向量维度。任一项变化都会安全降级为 `full`，不会跨不兼容模型复用。首次从 M5 `.7` 升级到 M6 时，已有快照没有 M6 指纹，因此所选仓库第一次扫描仍是 `full`；第二次相同 Commit 才应是 `unchanged`。

模块摘要指纹不包含源码行号，但复用摘要时会换成当前 Commit 的证据位置；因此只有行号移动而架构事实不变时可以复用摘要，同时页面仍显示新 Commit 的行号。事实文档的向量只依赖标题和正文，证据行号变化不会造成无意义的 Embedding 重算。

## 2. 外网验证与构建 `.8`

本次已经生成并验证的制品为：

```text
stellawiki-app-images-0.1.0-test.8-amd64.tar
SHA-256: eb8ffaff8cde3890f5a2e84bd9906d463c93b041c6580135f1099ec7599a539e
大小: 193239040 bytes
```

本次同时生成精简源码包：

```text
stellawiki-source-0.1.0-test.8.tar.gz
stellawiki-source-0.1.0-test.8.tar.gz.sha256
```

源码包自身包含本操作文档，因此不能在文档内嵌入其最终哈希后再重新打包；最终值以同目录 `.sha256` 文件为唯一依据，传输后必须用 `sha256sum -c` 验证。

`.8` 后端镜像挂载当前源码后 36 项测试全部通过，Web 生产构建通过；以下命令用于需要重新构建时复核。

在项目根目录执行后端全部测试和前端生产构建：

```bash
cd /path/to/StellaWiki/backend
PYTHONPATH=src python3 -m unittest discover -s tests -v

cd ../web
npm ci
npm run build
```

预期后端 36 项测试全部通过，前端构建成功。然后回到项目根目录构建完整的 `linux/amd64` 离线包。若本机使用 WSL 中的 Docker，可以复用 `.7` 后端依赖层；M6 修改了门户任务表，因此 Web 必须重新构建，不能设置 `WEB_BASE_IMAGE`：

```bash
cd /path/to/StellaWiki
BACKEND_BASE_IMAGE=stellawiki/stellawiki-api:0.1.0-test.7 \
  bash scripts/build/build-and-save-images.sh \
  0.1.0-test.8 \
  stellawiki-app-images-0.1.0-test.8-amd64.tar

sha256sum -c stellawiki-app-images-0.1.0-test.8-amd64.tar.sha256
docker run --rm \
  -v "$PWD/backend/tests:/app/tests:ro" \
  stellawiki/stellawiki-api:0.1.0-test.8 \
  python -m unittest discover -s /app/tests -v
```

送入内网的资源为同版完整项目、`.tar` 和 `.tar.sha256`。

## 3. 打包、上传并解压精简源码

以后每个阶段都必须让源码包版本与镜像标签一致。M6 的源码包已经生成；如需复核或重新生成，在外网 WSL 中执行：

```bash
cd /mnt/c/Users/16547/Documents/Codex/2026-09-10/w/outputs/StellaWiki
bash scripts/build/package-source.sh 0.1.0-test.8
sha256sum -c stellawiki-source-0.1.0-test.8.tar.gz.sha256
tar -tzf stellawiki-source-0.1.0-test.8.tar.gz | sed -n '1,40p'
```

脚本会排除 `web/node_modules`、`web/.next`、Python缓存、镜像包、旧源码包、日志、批次运行文件和所有实际 env，只保留源码、测试、脚本、部署清单、示例配置及文档。

把下面两个文件分别上传到 `.192` 和 `.193`：

```text
/opt/stellawiki-offline/source/stellawiki-source-0.1.0-test.8.tar.gz
/opt/stellawiki-offline/source/stellawiki-source-0.1.0-test.8.tar.gz.sha256
```

在两台机器分别以 root 执行相同的校验和暂存解压操作：

```bash
install -d -m 0755 /opt/stellawiki-offline/source
cd /opt/stellawiki-offline/source
sha256sum -c stellawiki-source-0.1.0-test.8.tar.gz.sha256

STELLA_STAGE="$(mktemp -d /opt/stellawiki-source.XXXXXX)"
tar -xzf stellawiki-source-0.1.0-test.8.tar.gz -C "$STELLA_STAGE"

test -f "$STELLA_STAGE/StellaWiki/backend/src/stellawiki/worker.py"
test -f "$STELLA_STAGE/StellaWiki/web/app/page.tsx"
test -f "$STELLA_STAGE/StellaWiki/scripts/m6/01-unchanged-commit-check.sh"
test -f "$STELLA_STAGE/StellaWiki/deployment/kubernetes/stellawiki-app.yaml"

install -d -m 0755 /opt/stellawiki
\cp -a -f -- "$STELLA_STAGE/StellaWiki/." /opt/stellawiki/
```

这里显式使用 `\cp -f`，绕过服务器上常见的 `alias cp='cp -i'`，因此覆盖同名源码文件时不会反复询问。源码包不包含实际 Secret，复制操作也不会删除目标目录中额外存在的配置文件。不要在更新前清空 `/opt/stellawiki`，也不要用 `yes | cp` 代替此命令。

在 `.192` 复核部署 Secret：

```bash
test -s /opt/stellawiki/deployment/kubernetes/stellawiki-secrets.env
chmod 0600 /opt/stellawiki/deployment/kubernetes/stellawiki-secrets.env
test -f /opt/stellawiki/scripts/m6/02-incremental-change-check.sh
```

在 `.193` 复核镜像仓库配置：

```bash
test -s /opt/stellawiki/deployment/kubernetes/registry-push.env
chmod 0600 /opt/stellawiki/deployment/kubernetes/registry-push.env
test -f /opt/stellawiki/scripts/k8s/push-stellawiki-images.sh
```

通用的后续阶段源码交付规则见 `docs/source-delivery.md`。M7、M8 及以后每份阶段操作文档都必须写入当次实际版本、配套 `.sha256` 文件及上述两台服务器更新步骤。

## 4. `.193` 导入并推送 `.8`

在工作节点 `.193` 以 root 执行：

```bash
cd /opt/stellawiki
sha256sum -c \
  /opt/stellawiki-offline/app/stellawiki-app-images-0.1.0-test.8-amd64.tar.sha256

bash scripts/k8s/import-stellawiki-images.sh --apply \
  /opt/stellawiki-offline/app/stellawiki-app-images-0.1.0-test.8-amd64.tar \
  0.1.0-test.8

bash scripts/k8s/push-stellawiki-images.sh --apply \
  deployment/kubernetes/registry-push.env \
  0.1.0-test.8
```

固定镜像前缀仍为：

```text
arti.nb.cn:80/public-project/fenjin-situat/213734-stella-wiki
```

## 5. `.192` 部署并自动迁移

M6 不需要手工执行 SQL。API 和 Worker 启动时使用 `ADD COLUMN IF NOT EXISTS` 增加任务模式、复用统计、文档指纹和快照构建统计，已有 M5 数据及已发布快照不会被删除。

```bash
cd /opt/stellawiki
bash scripts/k8s/deploy-stellawiki.sh --apply \
  'arti.nb.cn:80/public-project/fenjin-situat/213734-stella-wiki' \
  0.1.0-test.8 \
  deployment/kubernetes/stellawiki-secrets.env \
  deployment/kubernetes/stellawiki-app.yaml

kubectl -n stellawiki rollout status deployment/stellawiki-api --timeout=300s
kubectl -n stellawiki rollout status deployment/stellawiki-worker --timeout=300s
kubectl -n stellawiki rollout status deployment/stellawiki-web --timeout=300s
kubectl -n stellawiki get deployment \
  stellawiki-api stellawiki-worker stellawiki-web \
  -o custom-columns='NAME:.metadata.name,READY:.status.readyReplicas,IMAGE:.spec.template.spec.containers[0].image'
curl --fail --silent --show-error http://12.103.47.193:30800/ready \
  | /usr/bin/python3 -m json.tool
```

预期三个 Deployment 都使用 `.8`；Worker 仍为 2 个 Ready 副本。

## 6. 相同 Commit 零调用验收

从已经验收且当前不会提交新代码的一个 Java 试点仓库建立单仓库文件，例如 `m6-one-repo.yaml`：

```yaml
repositories:
  - name: m6-java-pilot
    ssh_url: ssh://git@dev.nbcb.com:30004/group/repository.git
```

执行脚本。它会先提交一次任务建立 M6 指纹基线，再立即提交第二次任务验证相同 Commit 复用：

```bash
cd /opt/stellawiki
bash scripts/m6/01-unchanged-commit-check.sh \
  m6-one-repo.yaml \
  14400 | tee m6-unchanged-check.log
```

第二个任务必须满足：

- `status=succeeded`、`scan_mode=unchanged`；
- `model_calls=0`；
- `generated_summaries=0`、`generated_embeddings=0`；
- `reused_documents=document_count`；
- Commit 与第一个任务完全相同。

脚本最终输出：

```text
PASS unchanged commit reused the published snapshot with zero model calls
```

如果旧版脚本在任务完成后报出 `AttributeError: 'str' object has no attribute 'get'`，说明 `JSONB` 统计被命令行驱动返回为 JSON 字符串，而旧脚本将其直接当作对象读取。更新精简源码后确认两个校验脚本均包含兼容解析：

```bash
grep -n 'isinstance(stats, str)' \
  scripts/m6/01-unchanged-commit-check.sh \
  scripts/m6/02-incremental-change-check.sh
```

该错误发生在最终断言阶段，不会把已经成功发布的扫描任务改成失败。更新脚本后可以直接重跑；相同 Commit 会走 `unchanged`，不会重新调用 Chat 或 Embedding 模型。

也可以在门户“扫描任务”页查看模式，或使用脚本打印任意任务的完整复用统计：

```bash
POD_NAME="$(kubectl -n stellawiki get pod \
  -l app=stellawiki-worker \
  --field-selector=status.phase=Running \
  -o jsonpath='{.items[0].metadata.name}')"

kubectl -n stellawiki exec "$POD_NAME" -- \
  python -m stellawiki.incremental_report --id TASK_ID --json \
  | /usr/bin/python3 -m json.tool
```

## 7. Commit 变化后的局部复用验收

在同一个专用试点仓库的默认分支提交一个范围明确的小改动，例如只修改一个模块中的 Controller/Service，或只新增一条不改变架构事实的 README 内容。确认新 Commit 已推送后执行：

```bash
cd /opt/stellawiki
bash scripts/m6/02-incremental-change-check.sh \
  m6-one-repo.yaml \
  14400 | tee m6-incremental-check.log
```

预期 `scan_mode=incremental`，并满足：

- `source_snapshot_id` 指向修改前已发布快照；
- `reused_summaries` 或 `reused_embeddings` 大于 0；
- `generated_embeddings < total_documents`；
- 新 Commit 的快照原子发布，旧快照变为 `archived`；
- 页面源码证据属于新 Commit，不沿用已经变化的旧行号。

如果改动影响了所有模块和所有文档，系统可以正确退化为 `full`。这种情况不表示错误，应改用“只修改单个模块”的试点提交验证局部复用。

## 8. 大型仓库回归

对 M5 中约 28 万可覆盖行的巨型 Java 仓库，在代码没有变化时再次提交一次。不要先做两次全量扫描；只要它已经通过 `.8` 完成过一次基线，下一次就应直接复用：

```bash
M2_TIMEOUT_SECONDS=14400 \
  bash scripts/m2/01-small-repo.sh m6-large-repo.yaml

kubectl -n stellawiki exec "$POD_NAME" -- \
  python -m stellawiki.incremental_report --id LARGE_TASK_ID --json \
  | /usr/bin/python3 -m json.tool
```

验收重点不是绝对秒数，而是 `scan_mode=unchanged`、模型调用为 0、快照和文档数与基线一致。Git 浅克隆仍会发生，因此总耗时不会为零，但不应再消耗半小时执行全部 `module-summary`。

## 9. 数据库与日志审计

以下查询只读取低敏统计，可在 DBeaver 执行：

```sql
SELECT id, repository_id, status, scan_mode, commit_id,
       reuse_stats, reused_snapshot_id, updated_at
FROM scan_tasks
ORDER BY id DESC
LIMIT 20;

SELECT id, repository_id, commit_id, status, document_count,
       build_stats, published_at
FROM knowledge_snapshots
ORDER BY id DESC
LIMIT 20;

SELECT task_id, phase, request_kind, count(*) AS calls,
       sum(input_items) AS input_items
FROM model_calls
WHERE task_id IN (BASELINE_TASK_ID, UNCHANGED_TASK_ID, INCREMENTAL_TASK_ID)
GROUP BY task_id, phase, request_kind
ORDER BY task_id, phase;
```

检查日志不得出现源码正文、模型密钥、SSH 私钥或数据库密码：

```bash
kubectl -n stellawiki logs \
  -l app=stellawiki-worker \
  --all-containers=true \
  --prefix=true \
  --since=4h \
  | tee m6-worker.log
```

## 10. M6 通过标准

以下条件全部满足后，M6 按试运行标准通过：

1. 后端 36 项测试和前端生产构建通过，API/Web 各 1 个 Pod、Worker 2 个 Pod 正常；
2. 首次 M6 基线任务成功发布 `m6-v1` 快照；
3. 同 Commit 第二次扫描为 `unchanged`，Chat/Embedding 均为 0 次；
4. 单模块小改动后任务为 `incremental`，至少复用一个摘要或向量，且新快照原子发布；
5. 门户任务页能区分 `full / incremental / unchanged` 并显示复用数量；
6. 巨型仓库相同 Commit 复测不再重新执行全部模块摘要和全文档 Embedding；
7. 日志及统计中没有凭据或完整源码泄露。
