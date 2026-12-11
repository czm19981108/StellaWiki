# 解析能力的复用与自研边界

上游仓库、固定 Commit、逐项采用结论和标注规则见 [`upstream-reuse.md`](upstream-reuse.md)。

StellaWiki 不应从零实现编程语言语法解析器，也不能指望直接搬用某个开源 DeepWiki 项目就覆盖内部技术栈。合理边界是：**复用成熟的底层解析能力，自研统一中间表示、框架语义规则和知识生成流程。**

| 层次 | 处理方式 | 首期选择 |
|---|---|---|
| 文件发现、忽略规则、构建清单读取 | 自研轻量编排 | 已实现基础版本 |
| Java/Python/TypeScript 语法树 | 复用开源解析器 | 先用 Tree-sitter 做统一快速解析；复杂 Java 语义按需引入 JavaParser/Spoon/JDT |
| Maven、package.json、pyproject 元数据 | 复用标准格式库或直接解析 | 首期使用标准库，遇到变量继承和有效 POM 再接 Maven 模型 |
| Spring MVC、Feign、MyBatis、RocketMQ 等语义 | 自研规则，复用 AST 结果 | P0 优先实现 Spring/MyBatis/Feign/RocketMQ |
| 内部统一框架、厂商框架 | 必须自研可配置适配规则 | 通过依赖坐标、注解、基类、配置键映射标准语义 |
| 调用关系、接口关系、SQL 关系 | 自研关系抽取与统一 IR | 每条边保留源码证据和置信等级 |
| 分块、Embedding、检索和 LLM 摘要 | 参考 DeepWiki-Open/OpenDeepWiki，按本项目约束重写 | 面向快照、权限和增量更新设计 |
| Wiki 页面、问答 API、MCP | 自研产品接口 | 先保持与奋进号、研小易、BBW 解耦 |

## 为什么开源项目不能直接提供全部能力

开源项目通常能提供仓库遍历、通用分块、向量检索、提示词和基本 Wiki 生成流程，但无法知道行内统一框架与外部引进框架中“某个注解/基类/配置项”代表什么业务语义。它们也不会天然满足 StellaWiki 的权限同步周期、快照原子发布、跨仓库系统视图和奋进号/BBW 接口边界。

因此首期不追求自研 parser，而把开发精力集中在以下差异化部分：

1. 多语言解析结果的统一中间表示；
2. Java 主流框架与内部框架规则；
3. 分层知识合成和增量重建；
4. 证据、权限和知识快照；
5. 面向 Wiki、API 与 MCP 的一致查询能力。

## 首期深度顺序

1. Java/Maven/Spring Boot/MyBatis/Feign/RocketMQ；
2. Python 的包、模块、Web 路由和依赖关系；
3. TypeScript/JavaScript 的包、页面/路由、API 请求和组件依赖；
4. Dubbo、Kafka、gRPC、JPA、Gradle 等按试点仓库实际出现频率补齐。

“适当考虑前端和 Python”在 P0 中意味着完成可靠的项目识别、符号/路由/依赖基础抽取和统一 IR 接入；不意味着十天内让三种语言达到完全相同的语义深度。
