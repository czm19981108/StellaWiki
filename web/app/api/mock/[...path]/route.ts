import {NextResponse} from "next/server";

type MockDocument = {id: number; kind: string; stable_key: string; title: string; content: string; evidence: Array<{path: string; line_start: number; line_end: number}>; source_type?: string; module?: string; process_group?: string; references?: Array<{number: number; kind: string; stable_key: string; title: string; content: string; evidence: Array<{path: string; line_start: number; line_end: number}>}>; related?: Array<{target_id: number; target_key: string; target_kind: string; target_title: string; relation_kind: string; via_fact_key: string; business_evidence: {path: string; line_start: number}; technical_evidence: {path: string; line_start: number}}>; aliases?: Array<{term: string; alias: string; fact_key: string; path: string; line_start: number}>};

const names = [
  "revolution", "project-service", "ecpp-main-service", "bcpp-main-service",
  "dms-main-web", "dms-main-service", "crm-server", "loan-gateway",
  "settlement-core", "risk-engine", "account-center", "customer-profile",
  "message-dispatcher", "report-platform", "workflow-service", "audit-center",
  "payment-router", "contract-service", "document-center", "batch-scheduler",
  "rule-platform", "channel-adapter", "data-api", "operation-console",
];

const repositories = names.map((name, index) => ({
  id: index + 1, name: `demo-${index + 1}`, display_name: name,
  ssh_url: `ssh://git@dev.nbcb.com:30004/enterprise/demo/${name}.git`,
  default_branch: "master", last_commit: `${String(index + 1).padStart(2, "0")}527896ad5448d018c6ec3af60fa52fcec1b2f2`,
  latest_task_status: "succeeded", latest_task_id: 100 + index,
  latest_task_at: new Date(Date.UTC(2026, 9, 3, 10, index)).toISOString(),
  document_count: 56 + index * 7, snapshot_id: 200 + index,
  published_at: new Date(Date.UTC(2026, 8, 30, 8, index)).toISOString(),
  document_kinds: {"wiki-page": 6, "repository-summary": 1, "module-summary": 4, component: 18, "http-endpoint": 12, sql: 8, relation: 6, "remote-call": 4, "rpc-endpoint": 3, "message-endpoint": 2, "business-fact": 3, "business-overview": 1, "business-terms": 1, "business-rules": 1, "business-dictionary": 1, "business-process": 1},
}));

const kindTitles: Record<string, string[]> = {
  "repository-summary": ["项目简介"],
  "module-summary": ["业务 Web 模块", "核心服务模块", "公共 API 模块", "任务调度模块"],
  component: ["OrderDTO", "OrderService", "OrderMapper", "WorkflowService"],
  "http-endpoint": ["订单查询接口", "订单提交接口", "状态回调接口"],
  sql: ["订单主表查询", "流程状态更新", "审计流水写入"],
  relation: ["Web 到 Service 调用", "Service 到 Mapper 调用"],
  "remote-call": ["客户信息服务调用", "统一认证服务调用"],
  "rpc-endpoint": ["Dubbo 订单查询服务", "Dubbo 流程服务"],
  "message-endpoint": ["订单状态主题", "异步审计主题"],
  "wiki-page": ["项目简介与知识范围", "架构设计与组件边界", "组件交互与调用关系", "核心功能与服务入口", "数据流与持久化", "外部服务与协议集成"],
};

const wikiNavigation = {version: 1, sections: [
  {id: "overview", title: "项目概述", pages: [{id: "project-overview", title: "项目简介与知识范围", objective: "解释仓库边界与整体能力", document_kinds: ["repository-summary", "module-summary"]}]},
  {id: "architecture", title: "系统架构", pages: [
    {id: "architecture-boundaries", title: "架构设计与组件边界", objective: "说明模块分层和职责边界", document_kinds: ["module-summary", "component"]},
    {id: "component-interactions", title: "组件交互与调用关系", objective: "说明有证据支持的组件关系", document_kinds: ["relation", "component"]},
  ]},
  {id: "features", title: "核心功能", pages: [{id: "service-capabilities", title: "核心功能与服务入口", objective: "说明系统对外能力", document_kinds: ["http-endpoint", "rpc-endpoint"]}]},
  {id: "data", title: "数据流与存储", pages: [{id: "data-flow", title: "数据流与持久化", objective: "说明数据读写路径", document_kinds: ["sql", "message-endpoint"]}]},
  {id: "integration", title: "外部系统集成", pages: [{id: "external-integrations", title: "外部服务与协议集成", objective: "说明跨服务边界", document_kinds: ["remote-call", "rpc-endpoint"]}]},
]};

function wikiStableKey(title: string, index: number) {
  for (const section of wikiNavigation.sections) {
    const page = section.pages.find(item => item.title === title);
    if (page) return `wiki:${section.id}:${page.id}`;
  }
  return `wiki:overview:page-${index}`;
}

function documentsFor(repository: (typeof repositories)[number], kind: string): MockDocument[] {
  if (kind === "business-process") {
    const source = {number: 1, kind: "business-fact", stable_key: "business:demo-transition", title: "process-transition · README.md:30", content: "状态: 待审核 -> 已审核", evidence: [{path: "README.md", line_start: 30, line_end: 30}]};
    return [{id: repository.id * 1000 + 920, kind, stable_key: "business-process:transition:demo", title: "业务流程 · 状态迁移", content: '## 可确认的流程证据\n- 状态: 待审核 -> 已审核 [F1]\n\n## 流程图\n```mermaid\nflowchart TD\n  N1["待审核"]\n  N2["已审核"]\n  N1 -->|"状态迁移 F1"| N2\n```\n\n## 证据边界\n图中只呈现明确写出的状态方向。', evidence: source.evidence, references: [source]}];
  }
  if (["business-overview", "business-terms", "business-rules", "business-dictionary"].includes(kind)) {
    const source = kind === "business-rules" ? {number: 1, kind: "business-fact", stable_key: "business:demo-two", title: "validation · service/OrderDTO.java:18", content: "@Min(1) private Integer amount;", evidence: [{path: "service/OrderDTO.java", line_start: 18, line_end: 19}]} : {number: 1, kind: "business-fact", stable_key: "business:demo-one", title: "document-statement · README.md:12", content: "客户订单金额必须大于零。", evidence: [{path: "README.md", line_start: 12, line_end: 12}]};
    const title = {"business-overview": "业务概述", "business-terms": "业务术语", "business-rules": "显式规则与约束", "business-dictionary": "领域模型与数据字典"}[kind] || kind;
    return [{id: repository.id * 1000 + 910 + ["business-overview", "business-terms", "business-rules", "business-dictionary"].indexOf(kind), kind, stable_key: kind, title, content: `## ${title}\n- ${source.content} [F1]`, evidence: source.evidence, references: [source]}];
  }
  if (kind === "business-fact") return [
    {id: repository.id * 1000 + 900, kind, stable_key: "business:demo-one", title: "document-statement · README.md:12", content: "客户订单（简称客单）金额必须大于零。", source_type: "project-document", module: ".", evidence: [{path: "README.md", line_start: 12, line_end: 12}], aliases: [{term: "客户订单", alias: "客单", fact_key: "business:demo-one", path: "README.md", line_start: 12}]},
    {id: repository.id * 1000 + 901, kind, stable_key: "business:demo-two", title: "validation · service/OrderDTO.java:18", content: "@Min(1) private Integer amount;", source_type: "code-constraint", module: "service", evidence: [{path: "service/OrderDTO.java", line_start: 18, line_end: 19}], related: [{target_id: repository.id * 1000 + 40, target_key: "component:0", target_kind: "component", target_title: "OrderDTO", relation_kind: "same-file-nearby", via_fact_key: "business:demo-two", business_evidence: {path: "service/OrderDTO.java", line_start: 18}, technical_evidence: {path: "service/OrderDTO.java", line_start: 8}}]},
    {id: repository.id * 1000 + 902, kind, stable_key: "business:demo-transition", title: "process-transition · README.md:30", content: "状态: 待审核 -> 已审核", source_type: "project-document", module: ".", process_group: "README.md::业务流程#1", evidence: [{path: "README.md", line_start: 30, line_end: 30}]},
  ];
  const generated = (kindTitles[kind] || [kind]).map((title, index) => ({
    id: repository.id * 1000 + Object.keys(kindTitles).indexOf(kind) * 20 + index,
    kind, title, stable_key: kind === "wiki-page" ? wikiStableKey(title, index) : `${kind}:${index}`,
    content: kind === "wiki-page" ? `## ${title}\n\n**${repository.display_name}** 的本页内容由已发布的确定性事实组织而成。页面将模块、组件和调用证据串联为可阅读的工程说明，同时保留事实编号与源码位置。[F1]\n\n### 架构视图\n\n\`\`\`mermaid\nflowchart TD\n  A["HTTP Controller"] --> B["Application Service"]\n  B --> C["MyBatis Mapper"]\n  B --> D["Remote Client"]\n\`\`\`\n\n### 关键组成\n\n| 构件 | 可确认职责 | 证据 |\n| --- | --- | --- |\n| Controller | 暴露 HTTP 入口 | \`OrderController.java:18-36\` |\n| Service | 连接入口与数据访问 | \`OrderService.java:24-58\` |\n| Mapper | 承载 SQL 映射 | \`OrderMapper.xml:8-32\` |\n\n### 证据边界\n\n图中的节点和方向只表达静态扫描已确认的关系；运行时动态路由与条件分支仍需结合日志验证。`
      : kind === "repository-summary" ? `## 项目简介\n\n**${repository.display_name}** 是面向企业内部业务的 Java 微服务，负责请求接入、业务编排、数据持久化与跨服务协作。\n\n## 架构概览\n\n系统采用分层架构，并通过明确的接口边界隔离变化。\n\n| 层级 | 主要职责 | 代表组件 |\n| --- | --- | --- |\n| Web | HTTP 接口与参数校验 | OrderController |\n| Service | 核心业务编排 | OrderService |\n| Data | MyBatis 持久化 | OrderMapper |\n\n## 核心流程\n\n1. **请求接入**：Controller 校验输入并建立追踪上下文。\n2. **业务编排**：Service 聚合本地数据与远程服务结果。\n3. **结果发布**：事务完成后通过消息主题通知下游。`
      : `## ${title}\n\n该页面来自 **${repository.display_name}** 的确定性源码分析结果。\n\n- 说明模块职责与边界\n- 展示关键入口及调用关系\n- 保留可回溯的源码路径和行号证据`,
    evidence: [{path: `src/main/java/com/nbcb/${title.replace(/\s/g, "")}.java`, line_start: 18 + index, line_end: 36 + index}],
    references: kind === "wiki-page" ? [{number: 1, kind: "module-summary", stable_key: "module:web", title: "模块 web", content: "扫描确认 Web 模块提供 HTTP 入口，并由 Controller 调用 Service。", evidence: [{path: "src/main/java/com/nbcb/OrderController.java", line_start: 18, line_end: 36}]}] : [],
  })) as MockDocument[];
  if (kind === "component") { generated[0].evidence = [{path: "service/OrderDTO.java", line_start: 8, line_end: 8}]; generated[0].related = [{target_id: repository.id * 1000 + 901, target_key: "business:demo-two", target_kind: "business-fact", target_title: "validation · service/OrderDTO.java:18", relation_kind: "same-file-nearby", via_fact_key: "business:demo-two", business_evidence: {path: "service/OrderDTO.java", line_start: 18}, technical_evidence: {path: "service/OrderDTO.java", line_start: 8}}]; }
  return generated;
}

function page<T>(items: T[], request: Request, defaultSize = 20) {
  const url = new URL(request.url); const pageNumber = Math.max(1, Number(url.searchParams.get("page") || 1));
  const pageSize = Math.max(1, Number(url.searchParams.get("page_size") || defaultSize));
  const totalPages = Math.max(1, Math.ceil(items.length / pageSize)); const effectivePage = Math.min(pageNumber, totalPages);
  return {items: items.slice((effectivePage - 1) * pageSize, effectivePage * pageSize), page: effectivePage, page_size: pageSize, total: items.length, total_pages: totalPages};
}

export async function GET(request: Request, context: {params: Promise<{path: string[]}>}) {
  if (process.env.STELLAWIKI_PORTAL_DEMO !== "1") return new NextResponse(null, {status: 404});
  const {path} = await context.params; const route = path.join("/"); const url = new URL(request.url);
  if (route === "v1/repositories") {
    const query = (url.searchParams.get("q") || "").toLowerCase();
    const matches = repositories.filter(repository => repository.display_name.toLowerCase().includes(query));
    if ((url.searchParams.get("sort") || "recent") === "recent") matches.sort((left, right) => right.latest_task_at.localeCompare(left.latest_task_at));
    const result = page(matches, request); return NextResponse.json({...result, count: result.items.length, repositories: result.items});
  }
  const repositoryMatch = route.match(/^v1\/repositories\/(\d+)$/);
  if (repositoryMatch) {
    const repository = repositories.find(item => item.id === Number(repositoryMatch[1]));
    if (!repository) return NextResponse.json({detail: "repository not found"}, {status: 404});
    const kind = url.searchParams.get("kind") || "repository-summary"; const result = page(documentsFor(repository, kind), request, 12);
    return NextResponse.json({...repository, ...result, documents: result.items, checksum: "demo-checksum", wiki_navigation: wikiNavigation, build_stats: {business_generation_status: "complete", degraded_reasons: []}, profile: {modules: ["web", "service", "api", "job"]}});
  }
  if (route === "v1/tasks") {
    const tasks = Array.from({length: 45}, (_, index) => ({id: 145 - index, repository_id: repositories[index % repositories.length].id, repository_name: repositories[index % repositories.length].name, repository_display_name: repositories[index % repositories.length].display_name, status: index % 13 === 0 ? "failed" : "succeeded", attempts: 1, max_attempts: 3, branch: "master", commit_id: repositories[index % repositories.length].last_commit, updated_at: new Date().toISOString(), started_at: new Date(Date.now() - 125000).toISOString(), duration_seconds: 125, scan_mode: index % 3 === 0 ? "incremental" : "full"}));
    const result = page(tasks, request); return NextResponse.json({...result, count: result.items.length, tasks: result.items, status_counts: {total: 45, succeeded: 41, failed: 4, running: 0, queued: 0}});
  }
  if (route === "v1/model-calls") {
    const recent = Array.from({length: 44}, (_, index) => ({id: 500 - index, task_id: 145 - index, repository_name: repositories[index % repositories.length].name, repository_display_name: repositories[index % repositories.length].display_name, created_at: new Date().toISOString(), phase: index % 2 ? "module-summary" : "document-embedding", request_kind: index % 2 ? "chat" : "embedding", model: index % 2 ? "Qwen3.6-27B-ascend" : "Qwen3-Embedding-0.6B", input_items: index % 2 ? 1 : 16, input_tokens: 1800, output_tokens: index % 2 ? 720 : 0, max_output_tokens: index % 2 ? 2400 : null, finish_reason: index % 2 ? "stop" : null, truncated: false, duration_ms: 18600, status: "succeeded"}));
    const result = page(recent, request); return NextResponse.json({...result, recent: result.items, totals: {calls: 12501, failed: 6, truncated: 0, average_duration_ms: 1830, p95_duration_ms: 18750}, groups: []});
  }
  if (route === "v1/call-chains") {
    const calls = Array.from({length: 38}, (_, index) => ({id: 900 - index, caller_repository_name: "demo-1", caller_repository_display_name: "revolution", callee_repository_name: "demo-2", callee_repository_display_name: "project-service", caller_commit: repositories[0].last_commit, callee_commit: repositories[1].last_commit, protocol: index % 2 ? "dubbo" : "http", operation_key: index % 2 ? "com.nbcb.ProjectService#get" : "GET /api/projects/{id}", caller_symbol: "ProjectClient.get", callee_symbol: "ProjectController.get", target: "project-service", match_status: "confirmed", match_rule: "demo-two-sided-evidence", confidence: "high", caller_evidence: {path: "src/main/java/ProjectClient.java", line_start: 42}, callee_evidence: {path: "src/main/java/ProjectController.java", line_start: 31}}));
    const result = page(calls, request); return NextResponse.json({...result, count: result.items.length, calls: result.items, status_counts: {total: 38, confirmed: 38, candidate: 0, ambiguous: 0, unresolved: 0}});
  }
  if (route === "v1/search") {
    const repository = repositories.find(item => item.id === Number(url.searchParams.get("repository_id"))) || repositories[0];
    const kind = url.searchParams.get("knowledge_kind") || (url.searchParams.get("business_type") ? "business-fact" : "repository-summary");
    const businessType = url.searchParams.get("business_type");
    const module = url.searchParams.get("module");
    const query = (url.searchParams.get("q") || "").toLowerCase();
    const results = documentsFor(repository, kind).filter(item =>
      (!businessType || (item.kind === "business-fact" ? item.title.startsWith(businessType) : (item.references || []).some(ref => ref.title.startsWith(businessType)))) &&
      (!module || (item.kind === "business-fact" ? item.module === module : item.evidence.some(source => source.path === module || source.path.startsWith(`${module}/`)))) &&
      (!query || `${item.title} ${item.content}`.toLowerCase().includes(query) || (item.aliases || []).some(alias => `${alias.term} ${alias.alias}`.toLowerCase().includes(query)))
    ).map(item => ({...item, source_id: item.id, repository_id: repository.id, repository_name: repository.display_name, score: 0.8}));
    return NextResponse.json({query: url.searchParams.get("q"), mode: "hybrid", semantic_status: kind === "business-fact" ? "unavailable" : "available", count: results.length, results});
  }
  return NextResponse.json({detail: "mock route not found"}, {status: 404});
}

export async function POST(request: Request, context: {params: Promise<{path: string[]}>}) {
  if (process.env.STELLAWIKI_PORTAL_DEMO !== "1") return new NextResponse(null, {status: 404});
  const {path} = await context.params;
  if (path.join("/") !== "v1/scans") return NextResponse.json({detail: "mock route not found"}, {status: 404});
  const body = await request.json();
  const sshUrl = String(body.ssh_url || "").trim();
  if (!sshUrl.startsWith("ssh://") && !/^[\w.-]+@[\w.-]+:[^\s:]+$/.test(sshUrl)) {
    return NextResponse.json({detail: "repository URL must use git@host:path or ssh:// syntax"}, {status: 422});
  }
  const pathPart = sshUrl.startsWith("ssh://") ? new URL(sshUrl).pathname : sshUrl.split(":", 2)[1];
  const repositoryName = decodeURIComponent(pathPart.replace(/\/$/, "").split("/").pop() || "repository").replace(/\.git$/i, "");
  return NextResponse.json({task_id: 990, repository_id: 99, repository_name: repositoryName, ssh_url: sshUrl, status: "queued"}, {status: 202});
}
