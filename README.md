# StellaWiki

StellaWiki 是面向内部代码库的架构知识服务。当前仓库处于试运行版本，目标是先完成 30～40 个默认分支代码库的扫描、结构化解析、版本化发布和基础 Wiki 闭环。

## 当前范围

- Python/FastAPI 后端
- 独立扫描 Worker 进程
- TypeScript/Next.js Wiki 与监控门户
- PostgreSQL 作为元数据、任务和知识快照存储
- RabbitMQ 作为 P0 持久化消息队列
- OpenAI 兼容的内部 LLM 和 Embedding 服务
- Java/Maven/Spring/MyBatis 为首要深度解析对象
- 同时保留 Python 和前端项目分析插件

## 已实现

- 多语言项目画像框架
- Maven 多模块、Python、前端项目基础识别
- 可追溯的画像数据结构
- FastAPI 健康检查与本地目录画像接口
- OpenAI 兼容 LLM/Embedding 能力探测脚本
- 架构决策、迭代计划和技术亮点台账
- M2 仓库批量导入、SSH 默认分支浅克隆、PostgreSQL/RabbitMQ 扫描任务闭环（试运行验收通过）
- M3 Java/Spring/MyBatis 确定性解析（注解 SQL 与 Mapper XML 双仓库验收通过）
- M4 分层摘要、Embedding 批处理、知识快照原子发布及关键词/语义/混合检索初版
- M5 仓库 Wiki、任务失败范围、模型调用监控，以及 30～40 仓库分批试扫工具
- M6 相同 Commit 快照复用、模块摘要/文档向量内容缓存及增量扫描统计
- M7 大模块有界结构摘要、严格调用上界、输出截断门禁及生成质量遥测
- M8 Feign、Dubbo、Kafka、RocketMQ 跨仓库调用链与双端 Commit/源码证据
- M9 DeepWiki 风格知识阅读器、SSH 真实仓库名与全量列表服务端分页
- M9.1 最近扫描倒序、可直达 Wiki URL、Mermaid 缩放/导出与 Dubbo/Feign 出站集成页面保障

## 本地前端演示

无需数据库、消息队列、Git SSH 或模型服务即可验证门户：

```powershell
cd web
npm ci --ignore-scripts
npm run dev:demo
```

浏览器打开 `http://localhost:3200/`。该模式只提供本地模拟数据，不会进入生产构建或调用模型。

## 快速验证

```powershell
cd backend
$env:PYTHONPATH="src"
python -m unittest discover -s tests -v
```

安装运行依赖后启动 API：

```powershell
python -m uvicorn stellawiki.main:app --reload --port 8000
```

探测内网模型服务：

```powershell
python scripts/probe_openai_compat.py `
  --base-url http://MODEL-SERVICE/v1 `
  --chat-model Qwen3.6-27B-ascend `
  --embedding-model Qwen3-Embedding-0.6B `
  --api-key YOUR_KEY
```

脚本不会输出 API Key。默认测试普通对话、JSON 输出、工具调用以及批量 Embedding 和向量维度，不会自动执行高成本的 200K 上下文探测。

在Kylin/Linux Bash中必须使用`python3`和反斜杠续行。为避免API Key进入Shell历史，推荐通过环境变量传入：

```bash
python3 --version
read -s -p "API Key: " STELLA_MODEL_API_KEY; echo
export STELLA_MODEL_API_KEY
python3 scripts/probe_openai_compat.py \
  --base-url http://MODEL-SERVICE/v1 \
  --chat-model Qwen3.6-27B-ascend \
  --embedding-model Qwen3-Embedding-0.6B
unset STELLA_MODEL_API_KEY
```

探针脚本最低支持Python 3.6；StellaWiki服务端仍计划使用Python 3.11或更高版本。

无需安装后端依赖即可生成单仓库画像：

```powershell
python scripts/profile_repository.py D:\repos\sample --output profile.json
```

对一批内网 Java 仓库生成聚合技术栈统计：

```powershell
python scripts/inventory_java_stack.py D:\repos --top 100 --output java-stack.json
```

统计文件不包含源码和文件路径，但依赖坐标、包名、注解名仍可能暴露内部框架名称，带出内网前应人工检查。

## 文档

- `docs/architecture.md`：总体架构与演进边界
- `docs/implementation-plan.md`：十天试运行实施计划
- `docs/analyzer-strategy.md`：开源复用与自主实现的边界
- `docs/model-capabilities.md`：内网模型接口的已验证能力与待验证项
- `docs/model-call-inventory.md`：各阶段模型调用次数、计算公式及监控字段
- `docs/technical-highlights.md`：可用于汇报的算法与工程亮点台账
- `docs/test-environment.md`：测试环境服务器建议
- `docs/kubernetes-prerequisites.md`：Kylin测试集群安装前置处理与验收方案
- `docs/kubernetes-bootstrap.md`：最终kubeadm配置、离线镜像和集群初始化步骤
- `docs/test-deployment-runbook.md`：数据服务、备份恢复、应用镜像和Kubernetes部署步骤
- `docs/m2-repository-scans.md`：M2 仓库导入、SSH 密钥与任务验收步骤
- `docs/m3-java-parser.md`：M3 Java 解析器部署、试扫与证据验收步骤
- `docs/m4-generation-search.md`：M4 知识生成、快照发布与检索部署验收步骤
- `docs/m5-wiki-pilot.md`：M5 Wiki 门户、模型监控、离线部署与批量试扫验收步骤
- `docs/m6-incremental-scans.md`：M6 增量扫描、缓存、模型调用削减与巨型仓库验收步骤
- `docs/m7-summary-quality.md`：M7 大仓库分层摘要、截断门禁、离线部署与质量验收步骤
- `docs/m8-cross-repository-call-graph.md`：M8 跨仓库调用链、Dubbo 双仓验证、离线部署与验收步骤
- `docs/m9-portal-experience.md`：M9 门户产品化、真实仓库名、分页、离线部署与验收步骤
- `docs/source-delivery.md`：每个阶段精简源码包的打包、校验、上传和双机解压规范

Kylin服务器到位后可执行只读环境采集脚本：

```bash
bash scripts/collect_kylin_prerequisites.sh > kylin-prerequisites.txt
```
