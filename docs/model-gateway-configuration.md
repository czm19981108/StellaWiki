# 双模型网关与持久配置

此文档对应 `CHAT_BASE_URL`/`CHAT_API_KEY` 和 `EMBEDDING_BASE_URL`/`EMBEDDING_API_KEY` 的源码改动。**已交付的 `0.1.0-test.27` 镜像不包含该改动，不能仅改 `.27` 配置文件就声称双网关生效。**须先构建并验证后续版本的 API、Worker 镜像及同版本源码包，再部署。

## 配置位置

在 `.192` 的 `/opt/stellawiki/deployment/kubernetes/` 下保存两个实际配置文件：

| 文件 | 内容 | 发布源码包会否覆盖 |
| --- | --- | --- |
| `stellawiki-model.env` | 两个 Base URL、两个模型名、向量维度、模型超时和 token 等非密钥参数 | 不会，`package-source.sh` 排除实际 `*.env` |
| `stellawiki-secrets.env` | 数据库、RabbitMQ、镜像仓库及两组模型 API Key | 不会，`package-source.sh` 排除实际 `*.env` |

模板分别为 `stellawiki-model.env.example` 和 `stellawiki-secrets.env.example`。部署命令参数保持不变；部署脚本从传入的 `stellawiki-secrets.env` 同目录自动读取 `stellawiki-model.env`。缺文件、缺必填项或 Base URL 格式错误时会在更新 Kubernetes 资源之前退出。脚本只允许模型配置文件中出现已知非密钥键，防止把 API Key 意外放入 ConfigMap。

**首次迁移只做一次**：先按当前版本更新手册完成三机备份；覆盖新版源码后，在 `.192` 执行：

```bash
cd /opt/stellawiki
cp -n deployment/kubernetes/stellawiki-model.env.example \
  deployment/kubernetes/stellawiki-model.env
chmod 0600 deployment/kubernetes/stellawiki-model.env \
  deployment/kubernetes/stellawiki-secrets.env
vi deployment/kubernetes/stellawiki-model.env
vi deployment/kubernetes/stellawiki-secrets.env
```

编辑前用 `kubectl -n stellawiki get configmap stellawiki-config -o yaml` 对照旧配置，保留现场已有的模型名、维度、超时和 token 设置。将 Chat 网关地址及模型名填入 `CHAT_BASE_URL`、`CHAT_MODEL`；将向量网关地址及模型名填入 `EMBEDDING_BASE_URL`、`EMBEDDING_MODEL`。两个 URL 都填到兼容 OpenAI 的 API 基础路径（通常以 `/v1` 结束），不填具体的 `/chat/completions` 或 `/embeddings`。两个密钥分别填在 `stellawiki-secrets.env` 的 `CHAT_API_KEY`、`EMBEDDING_API_KEY`；若原有文件有 `MODEL_API_KEY`，首次迁移可保留以便旧版回滚，但新版本优先使用两组新键。不要打印或提交密钥。

`EMBEDDING_DIMENSIONS` 必须与向量网关实际返回长度一致。若更换向量模型，即使长度不变，也要重扫旧仓库以重建向量；长度变化还涉及数据库向量列迁移，不能只修改配置并直接升级。

## 部署后核验

使用该版本对应的部署手册完成镜像导入、推送和部署。然后只读核对 ConfigMap 与新 API/Worker Pod，避免显示密钥：

```bash
kubectl -n stellawiki get configmap stellawiki-config \
  -o jsonpath='{.data.CHAT_BASE_URL}{"\n"}{.data.CHAT_MODEL}{"\n"}{.data.EMBEDDING_BASE_URL}{"\n"}{.data.EMBEDDING_MODEL}{"\n"}{.data.EMBEDDING_DIMENSIONS}{"\n"}'
kubectl -n stellawiki exec deployment/stellawiki-api -- \
  printenv CHAT_BASE_URL CHAT_MODEL EMBEDDING_BASE_URL EMBEDDING_MODEL EMBEDDING_DIMENSIONS
kubectl -n stellawiki exec deployment/stellawiki-worker -- \
  printenv CHAT_BASE_URL CHAT_MODEL EMBEDDING_BASE_URL EMBEDDING_MODEL EMBEDDING_DIMENSIONS
```

再用一条小仓库新扫描验证 Chat 摘要和 Embedding 都成功；`/ready` 只能证明数据库和 RabbitMQ 就绪，不能证明两个模型网关可调用。若失败，按任务 ID 查看 Worker 日志和 `model-calls`，区分 `chat` 与 `embedding` 请求。

后续更新时，源码包只覆盖代码和 `.example` 模板，两个实际 `.env` 文件留在服务器上；部署脚本每次使用其中现有值重建 ConfigMap/Secret。若操作员主动修改实际 `.env` 文件，这次部署才会改变模型配置。仍应在每次更新前备份两文件和当前 ConfigMap/Secret，并在部署后检查 Pod 实际环境变量。
