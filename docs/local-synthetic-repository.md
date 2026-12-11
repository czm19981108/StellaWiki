# 本地脱敏测试仓库（第一版）

源码模板在 `test-projects/synthetic-revolution/`，使用虚构的设备维护申请业务。它是源码分析样例，不包含内网项目的真实源码、配置或业务数据，也不启动真实的 Spring、MyBatis、Dubbo 和 Kafka 服务。`synthetic-api` 提供接口与本地注解替身，`synthetic-web` 包含两个 HTTP 入口、注解 SQL、工作流校验、远端调用边界和 Kafka 消费端。

## 本地准备和静态验收

从 StellaWiki 项目根目录执行：

```powershell
python -X utf8 scripts/local-tests/verify_synthetic_repository.py
python -X utf8 scripts/local-tests/export_synthetic_repository.py C:\path\to\synthetic-revolution-local
python -X utf8 scripts/local-tests/verify_synthetic_repository.py C:\path\to\synthetic-revolution-local
git -C C:\path\to\synthetic-revolution-local status --short --branch
```

导出脚本拒绝覆盖已有目录。导出的目录有独立 `.git`、`main` 分支和初始提交，可作为后续本地扫描输入；源码模板仍由 StellaWiki `DEV` 分支维护。不要把它指向内网生产 Git 服务。

静态验收应识别 2 个 Maven 模块、2 个 HTTP 入口、4 条注解 SQL、1 个 Dubbo 消费端、1 个 Kafka 消费端，以及 README 和源码中可定位的业务事实。检查脚本同时验证关键引用的文件和行号仍存在。它不会调用模型、数据库或浏览器。

## 已知边界和后续门槛

- 本例约 15 个 Java 文件，不能复现真实大型仓库的 token、耗时、截断或降级问题。后续需要单独的规模测试。
- 当前扫描任务入口只接受 SSH 仓库 URL。独立的本地 Git 仓库不能直接通过正式任务 API 提交；本地完整扫描还需要测试专用的本地输入路径或本机 SSH 服务，且不得放宽生产接口的 SSH 校验。
- 这版仅完成静态解析与证据核验。构建新部署包前，还须在本地用真实或受控模型输出生成 Wiki，按需求文档逐页检查栏目、业务表达、引用和页面视觉效果。若模型网关仅在内网可用，本地测试结论必须注明此限制。
- 远端工作流的真实状态推进和 Kafka 生产方没有包含在本例中，不能从本例断言它们的实现或持久化行为。
