# M7 大仓库摘要质量与有界调用

M7 最初的递归分片方案在 28.8 万行 Java 仓库上暴露了三个问题：模型请求可能超过 180 秒、`module-summary-reduce` 输出不能保证比输入更短、八层后以 `summary hierarchy did not converge within 8 levels` 失败。`.11` 使用 `m7-v2` 有界结构摘要，彻底移除递归 LLM `part/reduce`。

## 1. `.11` 的处理方式

完整组件、接口、调用关系和 SQL 仍逐项保存为独立知识文档，供检索、证据回溯和 Embedding 使用。模块摘要只承担高层导航职责：

1. 小模块事实不超过 6000 字符时，直接调用一次 `module-summary`；
2. 大模块先在本地生成确定性结构摘要，包含完整事实数量、类型分布、代表样例和明确的省略数量；
3. 每个变化模块最多调用一次 `module-summary`，不再调用 `module-summary-part/reduce`；
4. 所有模块完成后最多调用一次 `repository-summary`；
5. 最终才为未命中缓存的知识文档执行批量 `document-embedding`。

结构摘要中的代表样例不是全部事实；完整事实始终保存在对应知识文档中，因此不会因摘要输入预算而丢失可检索证据。

默认参数：

| 配置 | 默认值 | 用途 |
|---|---:|---|
| `MODEL_REQUEST_TIMEOUT_SECONDS` | 300 | 单次 Chat/Embedding HTTP 请求超时 |
| `SUMMARY_INPUT_MAX_CHARS` | 6000 | 直接摘要或结构摘要的目标字符预算 |
| `MODULE_SUMMARY_MAX_TOKENS` | 2400 | 最终模块摘要输出上限 |
| `REPOSITORY_SUMMARY_MAX_TOKENS` | 2400 | 最终仓库摘要输出上限 |
| `SUMMARY_MAX_TOKENS` | 2400 | 其他摘要默认输出上限 |

模型返回 `finish_reason=length`，或服务未返回结束原因但输出达到上限时，调用仍会被截断门禁拒绝。`SummaryTruncatedError` 属于确定性质量错误，首次发生即终止任务；网络超时等瞬态错误仍允许重试。

生成兼容版本为 `m7-v2`。升级后第一次扫描会建立新基线；相同 Commit 的后续扫描仍为 `unchanged`，Chat 和 Embedding 调用均为 0。

## 2. 外网制品与测试结果

```text
stellawiki-app-images-0.1.0-test.11-amd64.tar
大小: 193334272 bytes
SHA-256: c685e8f8529feee7506665f2587410b3c3a443c9e14f9504fb6143ff9143cf38
```

镜像内 40 项后端测试通过。复核命令：

```bash
cd /mnt/c/Users/16547/Documents/Codex/2026-09-10/w/outputs/StellaWiki

docker run --rm \
  -v "$PWD/backend/tests:/app/tests:ro" \
  stellawiki/stellawiki-api:0.1.0-test.11 \
  python -m unittest discover -s /app/tests -v

sha256sum -c stellawiki-app-images-0.1.0-test.11-amd64.tar.sha256
```

## 3. 生成并上传精简源码

外网 WSL：

```bash
cd /mnt/c/Users/16547/Documents/Codex/2026-09-10/w/outputs/StellaWiki
bash scripts/build/package-source.sh 0.1.0-test.11
sha256sum -c stellawiki-source-0.1.0-test.11.tar.gz.sha256
```

把源码包和 `.sha256` 分别上传到 `.192`、`.193` 的 `/opt/stellawiki-offline/source/`，把镜像包和 `.sha256` 上传到 `.193` 的 `/opt/stellawiki-offline/app/`。

在 `.192` 和 `.193` 分别执行：

```bash
install -d -m 0755 /opt/stellawiki-offline/source
cd /opt/stellawiki-offline/source
sha256sum -c stellawiki-source-0.1.0-test.11.tar.gz.sha256

STELLA_STAGE="$(mktemp -d /opt/stellawiki-source.XXXXXX)"
tar -xzf stellawiki-source-0.1.0-test.11.tar.gz -C "$STELLA_STAGE"

test -f "$STELLA_STAGE/StellaWiki/backend/src/stellawiki/knowledge.py"
test -x "$STELLA_STAGE/StellaWiki/scripts/m7/01-summary-quality-check.sh"
test -x "$STELLA_STAGE/StellaWiki/scripts/m7/generate-java-validation-repo.sh"

install -d -m 0755 /opt/stellawiki
\cp -a -f -- "$STELLA_STAGE/StellaWiki/." /opt/stellawiki/
```

`.192` 复核本机 Secret：

```bash
test -s /opt/stellawiki/deployment/kubernetes/stellawiki-secrets.env
chmod 0600 /opt/stellawiki/deployment/kubernetes/stellawiki-secrets.env
```

`.193` 复核本机仓库配置：

```bash
test -s /opt/stellawiki/deployment/kubernetes/registry-push.env
chmod 0600 /opt/stellawiki/deployment/kubernetes/registry-push.env
```

## 4. `.193` 导入并推送 `.11`

```bash
cd /opt/stellawiki
sha256sum -c \
  /opt/stellawiki-offline/app/stellawiki-app-images-0.1.0-test.11-amd64.tar.sha256

bash scripts/k8s/import-stellawiki-images.sh --apply \
  /opt/stellawiki-offline/app/stellawiki-app-images-0.1.0-test.11-amd64.tar \
  0.1.0-test.11

bash scripts/k8s/push-stellawiki-images.sh --apply \
  deployment/kubernetes/registry-push.env \
  0.1.0-test.11
```

固定镜像前缀：

```text
arti.nb.cn:80/public-project/fenjin-situat/213734-stella-wiki
```

## 5. `.192` 部署和配置核对

```bash
cd /opt/stellawiki
bash scripts/k8s/deploy-stellawiki.sh --apply \
  'arti.nb.cn:80/public-project/fenjin-situat/213734-stella-wiki' \
  0.1.0-test.11 \
  deployment/kubernetes/stellawiki-secrets.env \
  deployment/kubernetes/stellawiki-app.yaml

kubectl -n stellawiki rollout status deployment/stellawiki-api --timeout=300s
kubectl -n stellawiki rollout status deployment/stellawiki-worker --timeout=300s
kubectl -n stellawiki rollout status deployment/stellawiki-web --timeout=300s

kubectl -n stellawiki get configmap stellawiki-config \
  -o jsonpath='{.data.MODEL_REQUEST_TIMEOUT_SECONDS}{"\n"}{.data.SUMMARY_INPUT_MAX_CHARS}{"\n"}{.data.MODULE_SUMMARY_MAX_TOKENS}{"\n"}{.data.REPOSITORY_SUMMARY_MAX_TOKENS}{"\n"}'
```

预期依次输出：

```text
300
6000
2400
2400
```

## 6. 专用 Java 验证仓库

外网已生成：

```text
stellawiki-m7-java-validation-v2.tar.gz
大小: 6609 bytes
SHA-256: 30004eba6dac855447d8f1a216dca863ca61e1322a80a3099ba3badeb382e291
```

它包含 3 个 Maven 模块、72 个 Spring/MyBatis 组件、96 个 HTTP 接口、216 条调用关系、120 条 SQL，覆盖 MyBatis 注解和 Mapper XML；没有凭据及业务数据。三个模块的原始事实分别约 45K、84K、19K 字符，足以稳定进入大模块结构摘要路径。

将压缩包传到可访问内网 Git 的机器，然后执行：

```bash
sha256sum -c stellawiki-m7-java-validation-v2.tar.gz.sha256
tar -xzf stellawiki-m7-java-validation-v2.tar.gz
cd stellawiki-m7-java-validation-v2

git init
git checkout -b master
git add .
git commit -m 'add StellaWiki M7 validation fixture'
git remote add origin '替换为新建内网仓库的SSH地址'
git push -u origin master
```

在 `.192` 创建导入文件：

```bash
cd /opt/stellawiki
vi m7-java-validation.yaml
```

内容：

```yaml
repositories:
  - name: m7-java-validation-v2
    ssh_url: ssh://git@替换为实际主机和端口/替换为实际仓库路径.git
```

提交扫描：

```bash
M2_TIMEOUT_SECONDS=3600 \
  bash scripts/m2/01-small-repo.sh m7-java-validation.yaml \
  | tee m7-java-validation.log

TASK_ID="$(sed -n 's/^task=\([0-9][0-9]*\);.*/\1/p' m7-java-validation.log | tail -1)"
test -n "$TASK_ID"
echo "TASK_ID=$TASK_ID"
```

## 7. 自动质量门禁

```bash
cd /opt/stellawiki
bash scripts/m7/01-summary-quality-check.sh "$TASK_ID" \
  | tee m7-summary-quality.log
```

通过条件：

- `parser_version=m7-v2`；
- `truncated_calls=0`、`finish_length_calls=0`；
- `summary_part_calls=0`、`summary_reduce_calls=0`；
- 3 个模块各最多一次 `module-summary`，仓库最多一次 `repository-summary`；
- 已发布模块摘要和完整事实文档均大于 0。

DBeaver 核对：

```sql
SELECT phase, status, input_tokens, output_tokens, max_output_tokens,
       duration_ms, finish_reason, truncated
FROM model_calls
WHERE task_id = TASK_ID
ORDER BY id;

SELECT phase, count(*) AS calls, sum(duration_ms) AS total_ms
FROM model_calls
WHERE task_id = TASK_ID
GROUP BY phase
ORDER BY phase;
```

预期不会再出现 `module-summary-part` 或 `module-summary-reduce`。

## 8. 相同 Commit 回归

```bash
cd /opt/stellawiki
bash scripts/m6/01-unchanged-commit-check.sh \
  m7-java-validation.yaml \
  3600 | tee m7-unchanged-regression.log
```

预期第二次任务为 `unchanged`，Chat 和 Embedding 调用均为 0。

## 9. 模型调用次数

设变化模块数为 `N_changed`，需要生成向量的文档数为 `D_changed`：

| 场景 | Chat 调用 | Embedding 调用 |
|---|---:|---:|
| 首次完整扫描 | `模块数 + 1` | `ceil(文档数 / 16)` |
| 大模块 | 每个模块仍只有 1 次 `module-summary` | 按完整事实文档数批处理 |
| 局部变化 | `N_changed + 1` | `ceil(D_changed / 16)` |
| 相同 Commit | 0 | 0 |
| 输出截断 | 首次截断即失败，不发布候选快照 | 只记录失败前已发生的调用 |

巨型真实仓库不再适合作为每个版本的第一轮冒烟测试。先用专用验证仓库通过完整链路，再把 28.8 万行仓库作为最终容量回归。

## 10. M7 通过标准

1. 镜像内 40 项测试通过，API/Web 各 1 个、Worker 2 个 Pod Ready；
2. 配置依次为 300 秒、6000 字符、模块/仓库输出上限 2400 Token；
3. 专用 Java 仓库成功发布 `m7-v2` 快照；
4. `module-summary-part/reduce` 调用数均为 0；
5. 模块摘要调用数不超过模块数，仓库摘要不超过 1 次；
6. 没有截断、超时或 hierarchy convergence 错误；
7. 页面抽检能看到完整事实数量、模块职责和证据文档；
8. 相同 Commit 回归为 `unchanged` 且模型调用为 0；
9. 日志、遥测和页面不包含 API Key、SSH 私钥、数据库密码或完整源码 Prompt。
