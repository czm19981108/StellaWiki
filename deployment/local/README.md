# Docker Desktop 本地对比

Windows PowerShell，Docker Desktop Linux 容器模式。在本目录执行。两个 Compose 项目分别为 stellawiki 和 deepwiki-open，使用 unless-stopped。启动后在 Docker Desktop 的 Containers 中按项目启停。手动停止后需手动启动。

## 准备

- 将 models.env.example 复制为私有目录下的 models.env，替换账户 ID 并填入两个平台各自的密钥。每行 KEY=value，不加引号。API 和 Worker 共用配置，缺项时终止，不回退到 DeepWiki 密钥。切换前确认队列为空且无运行中扫描。
- 复用原 PostgreSQL 时，首次切换前执行 `docker exec stellawiki-postgres-1 createdb -U stellawiki stella_glm_bgem3`。新环境先将 POSTGRES_DB 设置为默认库 stellawiki。不同嵌入模型使用独立数据库，回退时恢复旧模型配置与原库名并执行 up。
- 先核实 Workers Free 套餐和当天剩余额度。check 仅检查配置。允许发起真实请求后，在 PowerShell 执行以下命令，返回 1024 表示向量维度匹配。

```powershell
docker exec stellawiki-stellawiki-api-1 python -c "import asyncio; from stellawiki.model_client import ModelClient; print(len(asyncio.run(ModelClient.from_env().embed(['sample']))[0]))"
```

- DeepWiki-Open 工作树根目录的 .env 提供 GOOGLE_API_KEY。脚本仅提取该键。密钥会注入容器环境，不要分享 docker inspect 或展开后的 Compose 配置。
- 仓库外私有目录放置 local.key（单行数据库和队列共用密码）、mq-hostname（原 RabbitMQ 主机名）、git-ssh 目录（真实 SSH 扫描另配凭据）。复用数据时必须匹配原密码和节点名，先备份并停止旧实例，禁止同时挂载同一数据目录启动两个实例。
- 使用已有外部卷 stella-local-db、stella-local-mq。全新环境才使用 docker volume create 分别创建两卷，选择固定队列主机名。数据库只挂载 /var/lib/postgresql/data，队列挂载 /var/lib/rabbitmq。不得用清卷方式处理启动故障。
- 对比模式需要私有目录 samples.txt，每行一个本地仓库名，依次分配 90001 起的预览 ID。缓存位于 %APPDATA%/adalflow/wikicache/deepwiki_cache_local_local_<仓库名>_zh.json。先复制到独立备份目录。StellaWiki 只读挂载缓存，启动时读取，更新后重启 API。真实同 ID 记录优先，空库列表显示预览。仅用于详情阅读对比，搜索、证据、扫描统计不包含预览。

## 操作

```powershell
$params = @{ LocalRoot='D:\Private\StellaLocal'; DeepWikiRoot='D:\Projects\deepwiki-open'; Compare=$true }
.\manage.ps1 @params -Action check
# 仅首次或更新源码时构建，需可访问软件源
.\manage.ps1 @params -Action build
.\manage.ps1 @params -Action up
.\manage.ps1 @params -Action ps
python verify.py D:\Private\WikiBackup "$($params.LocalRoot)\samples.txt"
# 按需停止
.\manage.ps1 @params -Action stop
```

可加 -Project stella 或 -Project deep。取消 Compare 后执行 up 恢复标准 StellaWiki API。验证脚本读取两个 Web 代理与独立备份，逐页检查 ID 和正文，不发起扫描。浏览器分别访问 http://127.0.0.1:3001 和 http://127.0.0.1:3200 ，打开同一项目，展开第一组目录并切换第二篇，检查正文和刷新后定位。API 健康检查分别为 8001/health 和 8320/ready。若端口冲突，核对其他容器 HostConfig.PortBindings 和 Windows 监听进程。

## 对话协议

在本地 models.env 选择 CHAT_PROTOCOL=chat_completions（默认）或 CHAT_PROTOCOL=responses。CHAT_BASE_URL 填写到 /v1 为止。前者发送 messages 并读取 choices，后者使用 instructions、input 和 max_output_tokens，关闭 store，读取流式正文及完成事件。CHAT_STREAM_INCLUDE_USAGE 只影响 Chat Completions。向量配置独立。

执行原有 manage.ps1 up 后，在 Worker 中核验 CHAT_PROTOCOL，再用小仓库检查 model_calls 中的模型、输入输出用量、完成状态和页面来源。切换协议但沿用同名模型时，已有快照可能命中缓存。测量冷启动要使用隔离的数据库或仓库。恢复原协议时同时恢复对应的地址、模型和凭据。

## 限流与增量重试

本地 Compose 中每个扫描客户端分别对对话、向量请求设置 5 秒和 1 秒的最小发起间隔。多个 Worker 或其他应用共用同一密钥时仍可能竞争额度。单个请求最多尝试 5 次，遇到 429 等可恢复错误按 6、12、24、48 秒退避。若 Retry-After 更长则采用服务端等待时间，超过 120 秒时结束本轮请求。

对降级结果使用重试按钮，扫描器会重新检出并核对当前分支内容。模型、维度、解析版本一致时，可复用已发布快照中的匹配摘要、业务页、目录、正文和向量。目录变化可能使关联页面重新生成。未发布的进程中间状态无法恢复。核验时查看正文来源、build_stats.wiki_page_sources 和 model_calls，区分 AI 生成、已复用、源码回退与旧版未标注页面。

## 与内网 Kubernetes 的边界

StellaWiki 复用 backend、web Dockerfile，API 和两个 Worker 使用同一后端镜像内容。默认 local-p0 标签用于本机构建，可用 STELLA_TAG 指向本机已加载的同版发布镜像。对照 ../kubernetes/stellawiki-app.yaml，容器端口为 8000、3000，Worker 运行 python -m stellawiki.worker，使用 /workspaces 和只读 /run/secrets/stellawiki-git-ssh。对比覆盖文件不进入内网镜像。DeepWiki-Open 单独构建，Web 构建阶段保留 Next 默认分包，避免 CSS 作为脚本加载。

模型环境变量使用 StellaWiki 通用名称。外网 Google 模型使用 3072 维精确检索，内网 1024 维仍建 HNSW 索引。切换模型时勿直接混用向量库。Compose 无法验证内网调度、网络、权限及存储。对比模式不验证模型生成质量。
