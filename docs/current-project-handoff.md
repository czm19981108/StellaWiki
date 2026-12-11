# StellaWiki 当前项目交接

更新日期：2026-11-05

## 1. 工作目录与当前基线

- 本地源码：`C:\Users\16547\Documents\Codex\2026-09-10\w\outputs\StellaWiki`
- 当前已部署并完成主要验收的版本：`0.1.0-test.22`
- 当前目录不是 Git 工作树，不能依赖 `git status` 或历史提交判断改动范围。
- `.22` 的镜像包、源码包及 SHA-256 已位于项目根目录。
- 本文不保存任何内网 Secret、SSH 私钥或模型 API Key。

## 2. 已完成并验收的阶段

- M1～M7：项目画像、扫描任务、Java/Spring/MyBatis 解析、生成检索、Wiki 试运行、增量缓存、可信有界摘要均已完成验收。
- M8：Feign、Dubbo、Kafka、RocketMQ 跨仓调用链；用户已用两组共四个真实仓库完成 Dubbo 与 Feign 验收。
- M9 门户产品化：服务端分页、页码跳转、真实仓库名、最近扫描倒序、仓库搜索、DeepWiki 风格双栏阅读器、动态页面规划、按主题检索事实、页面级撰写、Mermaid、独立 URL、本地演示模式均已实现。
- `0.1.0-test.22` 已修复 Mermaid 错误外溢、单引号兼容、PNG 导出 Canvas 污染、深链接及子页面切换闪回列表、同类页面格式不统一等问题；用户在内网确认本轮修改基本通过。

详细状态以 `docs/implementation-plan.md`、`docs/m8-cross-repository-call-graph.md` 和 `docs/m9-portal-experience.md` 为准。

## 3. 2026-10-07 最新修复

真实 Feign caller 仓库 `revolution` 扫描时连续出现：

```text
SummaryTruncatedError: chat summary truncated at max_tokens=3200
```

这不是 Feign 解析失败，而是 `wiki-page` 输出达到配置上限。内网把 `WIKI_PAGE_MAX_TOKENS` 从 3200 调整为 4800 并重启 Worker 后，用户确认问题解决。

当前工作副本已同步修改：

- `.env.example`：`WIKI_PAGE_MAX_TOKENS=4800`
- `backend/src/stellawiki/knowledge.py`：默认值为 4800
- `scripts/k8s/deploy-stellawiki.sh`：ConfigMap 默认值为 4800
- `docs/m9-portal-experience.md`：输出上限说明为 4800
- `backend/tests/test_knowledge.py`：新增默认值回归测试

注意：这些修改发生在 `.22` 制品生成之后，尚未形成新的版本化源码包和镜像包。后续需要发布时必须使用新标签，不能覆盖 `.22` 制品。

## 3.1 2026-10-08 待发布的事实编号可追溯修复

当前 `.22` Wiki 正文显示 `[F1]` 等编号，但快照没有保存编号与输入事实的对照，页面上的“相关源码证据”也是合并列表，不能按 F1 直接定位。工作副本现已在新生成的 Wiki 页面上保存实际被引用的编号、事实原文、事实索引键和源码位置；门户点击正文编号可展开对应事实。数据库启动迁移增加 `knowledge_documents.fact_references`，生成兼容版本升为 `m9-wiki-v5`。旧快照没有该对照，须在下一版本部署后重新扫描目标仓库。此改动连同上述 4800 默认值均尚未打包或部署。

查询**当前 `.22` 快照**的 F1，可在能访问内网 API 的电脑上运行本地脚本，不需要重扫或改动服务器。先在浏览器中复制目标 Wiki 页的完整 URL（应包含 `/repositories/仓库ID/wiki/章节ID/页面ID`），再执行：

```powershell
python -X utf8 scripts/m9/resolve-wiki-f1.py 'http://12.103.47.193:30800/api/v1' '浏览器复制的Wiki页面URL'
```

脚本按 `.22` 的页面规划、事实类型顺序和相关性排序还原 F1，并输出事实原文及源码位置。已核对 `.22` 源码包中的选取算法与脚本一致。该脚本只读 API，不会修改快照。

## 4. 必须保持的设计边界

- StellaWiki 的确定性解析事实、源码路径和行号证据是事实底座；模型只负责摘要、页面规划和基于事实撰写，不能参与跨仓连边判定。
- Wiki 生成使用混合方案：事实文档 → 语言无关复杂度预算 → `wiki-plan` → 按主题检索事实 → `wiki-page` → 向量化发布。
- 页面预算为 4～12 页，不按代码行数或编程语言划分仓库规模。
- M7 已删除无法保证收敛的递归 `module-summary-part/reduce`；不要恢复该机制。
- 列表页面首版必须实现服务端分页，并支持输入页码快速跳转。
- Feign 与 Dubbo caller 只要存在可解析的出站事实，就必须保留外部调用页面。
- 同类 Wiki 页面应遵守稳定的章节、表格和 Mermaid 输出契约，同时只陈述真实证据支持的内容。
- `WIKI_PAGE_MAX_TOKENS=4800` 已由真实仓库验证；不要改动 `SUMMARY_MAX_TOKENS`、`MODULE_SUMMARY_MAX_TOKENS` 或超时配置来替代它。

## 5. 部署与制品约定

- 从 M6 起，每个新版本必须同时生成同版本应用镜像包和精简源码包，并各自生成 SHA-256。
- 源码包必须使用 `scripts/build/package-source.sh <版本>` 生成。
- 部署文档必须包含外网打包与校验、上传 `.192/.193`、暂存解压、覆盖 `/opt/stellawiki`、镜像导入、Secret/env 本机复核和滚动状态检查。
- 源码包不得包含实际 Secret、`web/node_modules`、`web/.next`、Python 缓存、历史镜像归档、日志或运行结果。
- Worker 当前保持 2 个副本；仅修改 ConfigMap 中 Worker 使用的环境变量时，需要滚动重启 `stellawiki-worker`。

## 6. 验证命令

后端：

```powershell
cd C:\Users\16547\Documents\Codex\2026-09-10\w\outputs\StellaWiki\backend
$env:PYTHONPATH="src"
python -m unittest discover -s tests -v
```

前端：

```powershell
cd C:\Users\16547\Documents\Codex\2026-09-10\w\outputs\StellaWiki\web
npm run build
```

本地演示：

```powershell
cd C:\Users\16547\Documents\Codex\2026-09-10\w\outputs\StellaWiki\web
npm run dev:demo
```

默认地址为 `http://localhost:3200/`；如果端口被占用，应显式选择其他端口，不要启动或恢复无关服务。此前本机 3000 端口曾被“蕉幻”服务占用，已要求永久停止。

## 7. 下一步建议

1. 先运行后端测试，确认 4800 默认值回归测试通过。
2. 用户提出下一批修改需求后，从本文和 `docs/implementation-plan.md` 继续，不重新设计已验收的 M7/M8/M9 能力。
3. 当需要交付内网时，选择新的测试版本号，重新构建 API、Worker、Web 镜像并生成同版本源码包；不要仅替换旧 `.22` 归档。
4. 长期增强可考虑：当 `wiki-page` 仍发生截断时，对单页执行一次更严格的压缩重试或确定性降级，避免整仓扫描失败；该项尚未实现，不应当作已完成功能。

## 8. 2026-11-05 `0.1.0-test.23` 维护发布

真实仓库 `mobilebank-bff-service` 的任务 90 在发布阶段连续三次出现 `UniqueViolationError`。根因是跨仓解析可能产生相同 `edge_key` 的重复边，而 `cross_repository_calls.edge_key` 为唯一列。工作副本现已在写库前确定性去重，并新增重复 Feign 事实回归测试。Worker 错误摘要现在保存安全的 PostgreSQL 约束名，日志使用异常堆栈，后续不再只有异常类型。

门户知识仓库页新增单仓扫描入口，业务人员可输入 SSH URL 创建任务；仓库名从 URL 末段派生，任务仍由既有 PostgreSQL/RabbitMQ/双 Worker 链路执行。入口只接受 SSH 地址，不保存凭据；正式身份权限仍属于暂缓项。

本版统一包含此前未发布的 4800 Token 默认值和 Wiki `[F1]` 事实引用对照。后端 62 项测试与 Web production build 已通过。版本构建、两台服务器源码更新、镜像导入推送、部署及任务 90 回归命令见 `docs/0.1.0-test.23-update.md`。

## 9. 2026-11-06 `0.1.0-test.24` 流式模型调用

任务 92 的三次扫描分别在 `module-summary` 或 `wiki-page` 阶段收到模型网关 `504 Gateway Timeout`；失败调用耗时均约 180 秒，而相同输入在其他尝试可成功，证明是推理耗时波动触发网关时限，不是模型名、鉴权或请求格式错误。

用户已从 `.192` Worker Pod 验证流式接口：HTTP 200、`text/event-stream`、响应头 4.918 秒、首正文 6.713 秒、197 个正文块、总耗时 94.205 秒，`finish_reason=stop` 且收到 `[DONE]`。工作副本现已把 Chat 调用改为流式消费，断流和 `429/502/503/504` 只重试当前调用；Embedding 保持非流式，截断门禁和原子发布边界不变。后端 66 项测试与 Web production build 已通过。构建、部署和任务 92 后续回归见 `docs/0.1.0-test.24-update.md`。
