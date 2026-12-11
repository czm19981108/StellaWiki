# DeepWiki 上游复用登记

本文件固定上游版本，并记录 StellaWiki 对上游代码和设计的采用情况。新增或修改复用项时，必须先更新本表，禁止只写“参考 DeepWiki”而不记录仓库、Commit 和原始文件。

## 1. 固定版本

| 上游 | 仓库 | 固定 Commit | 审计日期 | 许可证 |
|---|---|---|---|---|
| DeepWiki-Open | `https://github.com/AsyncFuncAI/deepwiki-open.git` | `d92819a9c9f3b99416e3580ff235fc9d3adf8b89` | 2026-09-20 | MIT |
| OpenDeepWiki | `https://github.com/AIDotNet/OpenDeepWiki.git` | `6aafd6c75af71b39d7c8b11422bc26d5fe487522` | 2026-09-20 | MIT |

后续升级必须新增一条版本记录并重新执行受影响里程碑的测试，不能直接把固定版本改成浮动的 `main`。

## 2. 标注规则

复用类型分为：

- **代码移植**：复制或翻译具体实现；目标文件必须注明上游仓库、Commit、原始路径和主要修改。
- **设计参考**：沿用流程、数据模型或边界，但没有复制具体表达；在本文件登记，不在源码中伪造版权头。
- **依赖复用**：直接使用上游同类的第三方库；记录依赖名称和采用原因。
- **不采用**：能力不匹配或会削弱 StellaWiki 的内部框架分析能力；保留判断依据，防止重复评估。

代码移植文件使用以下注释格式：

```text
Derived from: <repository URL>
Upstream commit: <full SHA>
Upstream path: <path>
Changes: <StellaWiki-specific changes>
License: MIT
```

## 3. M1 定向审计

| M1 能力 | 上游候选 | 结论 | 原因 |
|---|---|---|---|
| 本地目录遍历和文件过滤 | DeepWiki-Open `api/config.py`、`api/config/repo.json` | 设计参考，暂不移植 | 上游过滤器面向 RAG，会排除 `pyproject.toml` 等画像所需清单；StellaWiki 必须读取构建清单 |
| 仓库文件树和默认分支识别 | DeepWiki-Open `api/services/wiki/structure.py` | 延后到 M2/M4 组合 | M1 输入是已存在的本地目录；文件树和分支信息将在仓库接入后使用 |
| 浅克隆和凭据脱敏 | DeepWiki-Open `api/repository.py` | M2 代码移植候选 | 对 GitHub/GitLab/Bitbucket 有直接价值，但当前还未进入仓库接入阶段 |
| Git 克隆、更新、重试和 Commit 获取 | OpenDeepWiki `src/OpenDeepWiki/Services/Repositories/RepositoryAnalyzer.cs` | M2 设计参考并按 Python 重写 | 上游为 C#/LibGit2Sharp，不能直接用于 Python Worker，但边界和失败处理值得复用 |
| `.gitignore` 和隐藏目录过滤 | OpenDeepWiki `src/OpenDeepWiki/Agents/Tools/RepositoryFileFilter.cs`、`GitIgnoreRule.cs` | M2/M4 移植候选 | 完整语义超出当前轻量画像范围；进入持久化扫描工作区后再统一实现 |
| 仓库结构画像与扫描预算 | OpenDeepWiki `src/OpenDeepWiki/Services/Repositories/RepositoryScanPlanResolver.cs` | M4 设计参考 | 文件数、目录深度、宽度和关键文件适合决定后续 LLM/Embedding 扫描预算 |
| Maven 多模块及依赖坐标 | 两个上游均无可直接复用的同等实现 | 保留 StellaWiki 自研实现 | StellaWiki 当前实现更贴近 Java 内部项目画像 |
| Spring、MyBatis、Feign、RocketMQ 识别 | 两个上游均无可直接复用的同等实现 | 保留 StellaWiki 自研规则 | 属于本项目差异化能力，后续还要加入内部框架映射 |
| Python/前端构建清单识别 | 两个上游均无可直接复用的同等实现 | 保留 StellaWiki 自研实现 | 当前轻量实现直接解析 `pyproject.toml`、`requirements.txt` 和 `package.json` |

## 4. M1 实施决定

M1 保留以下统一入口和实现：

- `scripts/profile_repository.py`
- `backend/src/stellawiki/analyzers/profiler.py`
- `backend/src/stellawiki/domain/models.py`

这些文件当前没有复制两个上游的源码。保留它们不是放弃复用，而是因为上游当前没有等价的 Maven/内部 Java 框架画像实现。M1 使用真实仓库验收后，再根据缺口决定是否把上游的文件过滤思想接入统一扫描器。

## 5. 后续里程碑候选

| 里程碑 | 优先复用对象 |
|---|---|
| M2 仓库与扫描任务 | 两个上游的仓库获取、凭据脱敏、分支/Commit 识别、失败重试和工作区生命周期 |
| M3 Java 解析器 | 以成熟 AST 库为主；DeepWiki 上游仅作为流程参考，Java 框架语义由 StellaWiki 自研 |
| M4 生成、索引与发布 | DeepWiki-Open 的分块、Embedding、RAG 和 Wiki 结构生成；OpenDeepWiki 的扫描预算、增量处理和任务锁 |
| M5 Wiki 与测试部署 | 两个上游的仓库导航、Wiki 页面、任务状态和检索交互组件，按 StellaWiki API 重接 |

## 6. M2 实施登记

| StellaWiki 文件 | 上游参考 | 采用方式 | 说明 |
|---|---|---|---|
| `backend/src/stellawiki/repository_tasks.py` | DeepWiki-Open `api/repository.py`（固定 Commit 如上） | 设计参考 | 借鉴浅克隆/单分支边界；本项目仅允许 SSH，不移植上游的 HTTP Token URL 拼接代码 |
| `backend/src/stellawiki/repository_tasks.py`、`scan_store.py`、`worker.py` | OpenDeepWiki `src/OpenDeepWiki/Services/Repositories/RepositoryAnalyzer.cs`（固定 Commit 如上） | 设计参考 | 借鉴工作区、Commit 和重试生命周期；以 Python、PostgreSQL、RabbitMQ 独立实现，无源码复制 |
| `backend/src/stellawiki/analyzers/java.py` | 无直接源码复用 | StellaWiki 自研 | 面向行内 Java 试运行范围实现 Spring/MyBatis 确定性语义规则和源码证据；未复制两个上游项目的解析代码 |

M2 的 `.gitignore` 完整语义和增量文件扫描仍留待 M3/M4；当前 M2 只执行安全浅克隆、轻量画像和任务状态闭环。

## 7. M4 实施登记

| StellaWiki 文件 | 上游参考 | 采用方式 | 说明 |
|---|---|---|---|
| `backend/src/stellawiki/knowledge.py` | DeepWiki-Open 的分块、Embedding 与分层 Wiki 生成流程（固定 Commit 如上） | 设计参考 | 沿用“事实分块后分层生成与向量化”的流程边界；按 StellaWiki 的 M3 确定性事实、源码证据和模块模型重新实现，无源码复制 |
| `backend/src/stellawiki/model_client.py` | 两个上游的 OpenAI 兼容模型接入思路 | 设计参考 | 使用内部已验证的 Chat/Embedding 契约独立实现，固定温度、批次和向量维度校验；不复制上游客户端代码 |
| `backend/src/stellawiki/scan_store.py`、`worker.py` | OpenDeepWiki 的任务锁、增量处理和发布生命周期（固定 Commit 如上） | 设计参考 | 以 PostgreSQL 事务实现 StellaWiki 的构建、校验、旧快照归档、新快照发布和任务完成原子切换，无源码复制 |
| `backend/src/stellawiki/main.py`、`search_service.py` | DeepWiki-Open 的 RAG 检索边界 | 设计参考 | 独立实现仅查询已发布快照的关键词、pgvector 语义检索与 RRF 混合排序；权限过滤留待生产接入 |

M4 当前没有直接复制两个上游的源码。首版优先把 M3 可追溯 Java 事实接入知识生成和快照发布；上游更完整的文件过滤、扫描预算与增量分块将在 30～40 个仓库试扫数据形成后再决定是否移植。

## 8. M5 实施登记

| StellaWiki 文件 | 上游参考 | 采用方式 | 说明 |
|---|---|---|---|
| `web/app/page.tsx`、`web/app/globals.css` | 两个上游的仓库导航、Wiki 阅读与检索交互边界（固定 Commit 如上） | 设计参考 | 按 StellaWiki 的仓库、已发布快照、任务与模型遥测 API 独立实现，无源码或样式复制 |
| `backend/src/stellawiki/portal_store.py`、`main.py` | OpenDeepWiki 的任务状态与仓库视图边界 | 设计参考 | 使用现有 PostgreSQL 数据模型实现只读门户查询，并确保仅展示已发布知识；无源码复制 |
| `backend/src/stellawiki/model_client.py`、`portal_store.py` | 无上游等价实现 | StellaWiki 自研 | 为行内模型调用记录低敏遥测，明确不保存凭据、源码 Prompt 或模型完整响应 |
| `scripts/m5/*.sh` | 无直接源码复用 | StellaWiki 自研 | 提供 1～40 仓库批量提交、状态观察和门户自动验收，适配当前 Kylin/Kubernetes 测试环境 |

M5 当前没有直接复制两个上游的源码。门户采用其通用信息架构作为设计参考，但围绕 StellaWiki 的确定性 Java 事实、原子发布和模型调用可观测性重新实现。
