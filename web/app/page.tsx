"use client";

import {FormEvent, ReactNode, useCallback, useEffect, useMemo, useState} from "react";
import {usePathname, useRouter} from "next/navigation";
import MermaidDiagram from "./MermaidDiagram";

type Repository = {
  id: number; name: string; display_name?: string; ssh_url?: string; default_branch?: string; last_commit?: string;
  latest_task_status?: string; latest_task_id?: number; document_count?: number;
  latest_task_at?: string; snapshot_id?: number; document_kinds?: Record<string, number>; published_at?: string;
};
type Evidence = {path?: string; line_start?: number; line_end?: number};
type FactReference = {number: number; kind: string; stable_key: string; title: string; content: string; evidence: Evidence[]};
type RelatedKnowledge = {target_id: number; target_key: string; target_kind: string; target_title: string; relation_kind: string; via_fact_key: string; business_evidence: Evidence; technical_evidence: Evidence};
type BusinessAlias = {term: string; alias: string; fact_key: string; path: string; line_start: number};
type Document = {id: number; kind: string; stable_key: string; title: string; content: string; evidence: Evidence[]; references?: FactReference[]; source_type?: string; module?: string; process_group?: string; related?: RelatedKnowledge[]; aliases?: BusinessAlias[]};
type PageMeta = {page: number; page_size: number; total: number; total_pages: number};
type WikiPageDefinition = {id: string; title: string; objective: string; document_kinds?: string[]};
type WikiNavigation = {version?: number; format?: string; sections?: Array<{id: string; title: string; pages: WikiPageDefinition[]}>};
type BusinessCoverage = {eligible: number; included: number; model_input: number; cited: number; pages: number; source_only_pages: number; not_included: number};
type BusinessExtraction = {scanned_files: number; eligible_files: number; extracted_facts: number; oversize_files: number; duplicate_excerpts: number; facts_by_type: Record<string, number>};
type RepositoryDetail = Repository & PageMeta & {documents: Document[]; checksum?: string; profile?: {modules?: string[]; analysis_coverage?: Record<string, {status: string; files: number; scope?: string}>}; wiki_navigation?: WikiNavigation; build_stats?: {wiki_page_sources?: Record<string, "model" | "fallback" | "reused">; business_wiki_page_failures?: Array<{stable_key:string}>; business_generation_status?: string; degraded_reasons?: string[]; business_extraction?: BusinessExtraction; business_coverage?: Record<string, BusinessCoverage>; business_page_failures?: Record<string, string>; wiki_page_fallbacks?: Array<{stable_key: string; reason: string}>}};
type Task = {id: number; repository_id: number; repository_name: string; status: string; attempts: number;
  repository_display_name?: string;
  max_attempts: number; branch?: string; commit_id?: string; error_summary?: string; updated_at?: string;
  started_at?: string; duration_seconds?: number; scan_mode?: string; reuse_stats?: Record<string, number>;
  scan_progress?: {phase?: string; completed?: number; total?: number; phase_calls?: number; updated_at?: string; attempt?: number}};
type ModelReport = PageMeta & {totals: Record<string, number>; groups: Array<Record<string, string | number>>;
  recent: Array<Record<string, string | number | boolean | null>>};
type SearchResult = Document & {repository_name: string; repository_id: number; score: number; source_id?: number; business_type?: string};
type CallChain = {id: number; caller_repository_name: string; callee_repository_name?: string;
  caller_repository_display_name?: string; callee_repository_display_name?: string;
  caller_commit: string; callee_commit?: string; protocol: string; operation_key: string;
  caller_symbol: string; callee_symbol?: string; target: string; match_status: string;
  match_rule: string; confidence: string; caller_evidence: Evidence; callee_evidence: Evidence};
type Section = "overview" | "repositories" | "chains" | "tasks" | "models";
type RepositoryPage = PageMeta & {repositories: Repository[]};
type TaskPage = PageMeta & {tasks: Task[]; status_counts: Record<string, number>};
type ChainPage = PageMeta & {calls: CallChain[]; status_counts: Record<string, number>};
type WikiSectionDefinition = {id: string; title: string; description: string; kinds: string[]};
type ScanSubmission = {task_id: number; repository_id: number; repository_name: string; ssh_url: string; status: string};

const firstPage: PageMeta = {page: 1, page_size: 20, total: 0, total_pages: 1};

const kindLabels: Record<string, string> = {
  "repository-summary": "仓库摘要", "module-summary": "模块", "analysis-coverage": "分析覆盖", component: "组件",
  "http-endpoint": "接口", "page-route": "页面路由", sql: "数据关系", relation: "调用关系",
  "remote-call": "远程调用", "rpc-endpoint": "RPC", "message-endpoint": "消息端点",
  "wiki-page": "Wiki 页面", "wiki-plan": "Wiki 规划", "business-fact": "业务候选事实",
  "business-overview": "业务概述", "business-terms": "业务术语",
  "business-rules": "显式规则与约束", "business-dictionary": "领域模型与数据字典",
  "business-process": "有证据的业务流程",
};
const scanPhaseLabels: Record<string, string> = {clone: "克隆代码", profile: "分析代码", "business-facts": "抽取业务事实", "module-summary": "模块摘要", "repository-summary": "仓库摘要", "wiki-plan": "规划 Wiki", "wiki-page": "生成 Wiki 页", "business-pages": "生成业务页", "business-overview": "业务概述", "business-terms": "业务术语", "business-rules": "业务规则", "business-dictionary": "数据字典", embedding: "生成向量", "document-embedding": "生成向量", publish: "发布快照", complete: "完成"};

const wikiSections: WikiSectionDefinition[] = [
  {id: "business", title: "业务事实索引", description: "候选事实及来源摘录", kinds: ["business-overview", "business-terms", "business-rules", "business-dictionary", "business-process", "business-fact"]},
  {id: "overview", title: "项目概述", description: "仓库定位与整体能力", kinds: ["repository-summary", "analysis-coverage"]},
  {id: "architecture", title: "系统架构", description: "模块、组件与内部依赖", kinds: ["module-summary", "component", "page-route", "relation"]},
  {id: "features", title: "核心功能", description: "HTTP 与 RPC 对外能力", kinds: ["http-endpoint", "rpc-endpoint"]},
  {id: "data", title: "数据流与存储", description: "SQL、数据表与消息流", kinds: ["sql", "message-endpoint"]},
  {id: "integration", title: "外部系统集成", description: "跨服务远程调用", kinds: ["remote-call"]},
];

function shortCommit(commit?: string) { return commit ? commit.slice(0, 10) : "—"; }
function formatDate(value?: string) { return value ? new Date(value).toLocaleString("zh-CN") : "—"; }
function formatDuration(seconds?: number) {
  if (seconds === undefined || seconds === null) return "—";
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const remaining = Math.floor(seconds % 60);
  return hours > 0 ? `${hours}时 ${minutes}分 ${remaining}秒` : `${minutes}分 ${remaining}秒`;
}
function statusClass(status?: string) { return `status status-${status || "unknown"}`; }
function repositoryLabel(repository: Repository) { return repository.display_name || repository.name; }
function sectionPath(section: Section) {
  return {overview: "/", repositories: "/repositories", chains: "/chains", tasks: "/tasks", models: "/models"}[section];
}
function parsePortalPath(pathname: string): {section: Section; repositoryId?: number; kind?: string; stableKey?: string; documentId?: number} {
  const parts = pathname.split("/").filter(Boolean).map(part => decodeURIComponent(part));
  if (parts[0] === "repositories") {
    const repositoryId = Number(parts[1]);
    if (!Number.isInteger(repositoryId)) return {section: "repositories"};
    if (parts[2] === "wiki" && parts[3] && parts[4]) return {section: "repositories", repositoryId, kind: "wiki-page", stableKey: `wiki:${parts[3]}:${parts[4]}`};
    if (parts[2] === "facts" && parts[3]) return {section: "repositories", repositoryId, kind: parts[3], documentId: parts[4] ? Number(parts[4]) : undefined};
    return {section: "repositories", repositoryId, kind: "wiki-page"};
  }
  if (parts[0] === "chains") return {section: "chains"};
  if (parts[0] === "tasks") return {section: "tasks"};
  if (parts[0] === "models") return {section: "models"};
  return {section: "overview"};
}

async function getJson<T>(url: string): Promise<T> {
  const response = await fetch(url, {cache: "no-store"});
  if (!response.ok) throw new Error(`${response.status} ${response.statusText}`);
  return response.json();
}
async function postJson<T>(url: string, body: object): Promise<T> {
  const response = await fetch(url, {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || `${response.status} ${response.statusText}`);
  return data;
}

export default function Home() {
  const pathname = usePathname();
  const router = useRouter();
  const route = useMemo(() => parsePortalPath(pathname), [pathname]);
  const section = route.section;
  const [repositories, setRepositories] = useState<Repository[]>([]);
  const [repositoryPage, setRepositoryPage] = useState<PageMeta>(firstPage);
  const [overviewRepositories, setOverviewRepositories] = useState<Repository[]>([]);
  const [repositorySearchInput, setRepositorySearchInput] = useState("");
  const [repositoryQuery, setRepositoryQuery] = useState("");
  const [scanSshUrl, setScanSshUrl] = useState("");
  const [scanSubmitting, setScanSubmitting] = useState(false);
  const [scanSubmission, setScanSubmission] = useState<ScanSubmission | null>(null);
  const [scanError, setScanError] = useState("");
  const [tasks, setTasks] = useState<Task[]>([]);
  const [taskPage, setTaskPage] = useState<PageMeta>(firstPage);
  const [taskCounts, setTaskCounts] = useState<Record<string, number>>({});
  const [models, setModels] = useState<ModelReport>({...firstPage, totals: {}, groups: [], recent: []});
  const [chains, setChains] = useState<CallChain[]>([]);
  const [chainPage, setChainPage] = useState<PageMeta>(firstPage);
  const [chainCounts, setChainCounts] = useState<Record<string, number>>({});
  const [detail, setDetail] = useState<RepositoryDetail | null>(null);
  const [detailKind, setDetailKind] = useState("repository-summary");
  const [selectedDocumentId, setSelectedDocumentId] = useState<number | null>(null);
  const [query, setQuery] = useState("");
  const [searchResults, setSearchResults] = useState<SearchResult[]>([]);
  const [semanticStatus, setSemanticStatus] = useState("available");
  const [searchScopeRepositoryId, setSearchScopeRepositoryId] = useState<number | null>(null);
  const [knowledgeKindFilter, setKnowledgeKindFilter] = useState("");
  const [businessTypeFilter, setBusinessTypeFilter] = useState("");
  const [moduleFilter, setModuleFilter] = useState("");
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");

  const loadRepositories = useCallback(async (page: number, query = "") => {
    const filter = query ? `&q=${encodeURIComponent(query)}` : "";
    const data = await getJson<RepositoryPage>(`/backend/v1/repositories?page=${page}&page_size=20&sort=recent${filter}`);
    setRepositories(data.repositories); setRepositoryPage(data);
  }, []);
  const loadOverviewRepositories = useCallback(async () => {
    const data = await getJson<RepositoryPage>("/backend/v1/repositories?page=1&page_size=6&sort=recent");
    setOverviewRepositories(data.repositories.filter(repository => repository.snapshot_id));
  }, []);
  const loadTasks = useCallback(async (page: number) => {
    const data = await getJson<TaskPage>(`/backend/v1/tasks?page=${page}&page_size=20`);
    setTasks(data.tasks); setTaskPage(data); setTaskCounts(data.status_counts);
  }, []);
  const loadModels = useCallback(async (page: number) => {
    setModels(await getJson<ModelReport>(`/backend/v1/model-calls?page=${page}&page_size=20`));
  }, []);
  const loadChains = useCallback(async (page: number) => {
    const data = await getJson<ChainPage>(`/backend/v1/call-chains?page=${page}&page_size=20`);
    setChains(data.calls); setChainPage(data); setChainCounts(data.status_counts);
  }, []);

  const refresh = useCallback(async () => {
    setBusy(true); setError(""); setRepositorySearchInput(""); setRepositoryQuery("");
    try {
      await Promise.all([
        loadRepositories(1), loadOverviewRepositories(),
        loadTasks(1), loadModels(1), loadChains(1),
      ]);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "加载失败"); }
    finally { setBusy(false); }
  }, [loadChains, loadModels, loadOverviewRepositories, loadRepositories, loadTasks]);

  useEffect(() => { void refresh(); }, [refresh]);

  useEffect(() => {
    if (section !== "tasks") return;
    const timer = window.setInterval(() => { void loadTasks(taskPage.page); }, 5000);
    return () => window.clearInterval(timer);
  }, [section, taskPage.page, loadTasks]);

  useEffect(() => {
    if (route.repositoryId) {
      const kind = route.kind || "wiki-page";
      setDetailKind(kind);
      void loadRepositoryDetail(route.repositoryId, kind, 1, route.stableKey, route.documentId);
    } else if (route.section === "repositories") {
      setDetail(null); setSelectedDocumentId(null);
    }
  }, [route.repositoryId, route.kind, route.stableKey, route.documentId, route.section]);

  useEffect(() => { setModuleFilter(""); }, [route.repositoryId]);

  async function loadRepositoryDetail(repositoryId: number, kind: string, page: number, preferredStableKey?: string, preferredDocumentId?: number) {
    setError(""); setBusy(true);
    try {
      let actualKind = kind;
      let data = await getJson<RepositoryDetail>(`/backend/v1/repositories/${repositoryId}?kind=${encodeURIComponent(actualKind)}&page=${page}&page_size=12${preferredDocumentId ? `&document_id=${preferredDocumentId}` : ""}${preferredStableKey ? `&stable_key=${encodeURIComponent(preferredStableKey)}` : ""}`);
      if (actualKind === "wiki-page" && data.documents.length === 0 && !(data.document_kinds?.["wiki-page"] || 0)) {
        actualKind = "repository-summary";
        data = await getJson<RepositoryDetail>(`/backend/v1/repositories/${repositoryId}?kind=repository-summary&page=1&page_size=12`);
        setDetailKind(actualKind);
      }
      setDetail(data);
      setSelectedDocumentId(current =>
        data.documents.find(document => document.stable_key === preferredStableKey)?.id ||
        (preferredDocumentId && data.documents.some(document => document.id === preferredDocumentId) ? preferredDocumentId : null) ||
        (data.documents.some(document => document.id === current)
          ? current : data.documents[0]?.id || null)
      );
    } catch (reason) { setError(reason instanceof Error ? reason.message : "仓库加载失败"); }
    finally { setBusy(false); }
  }

  async function openRepository(repository: Repository) {
    router.push(`/repositories/${repository.id}`);
  }

  async function selectWikiPage(stableKey: string) {
    if (!detail) return;
    const [, sectionId, pageId] = stableKey.split(":");
    router.push(`/repositories/${detail.id}/wiki/${encodeURIComponent(sectionId)}/${encodeURIComponent(pageId)}`);
  }

  function selectFactKind(kind: string) {
    if (detail) router.push(`/repositories/${detail.id}/facts/${encodeURIComponent(kind)}`);
  }

  function selectFactDocument(document: Document) {
    if (detail) router.push(`/repositories/${detail.id}/facts/${encodeURIComponent(document.kind)}/${document.id}`);
  }

  async function changePage(loader: (page: number) => Promise<void>, page: number) {
    setBusy(true); setError("");
    try { await loader(page); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "分页加载失败"); }
    finally { setBusy(false); }
  }

  async function search(event: FormEvent) {
    event.preventDefault();
    if (!query.trim()) return;
    setBusy(true); setError("");
    const repository = section === "repositories" && detail ? `&repository_id=${detail.id}` : "";
    const filters = `${knowledgeKindFilter ? `&knowledge_kind=${encodeURIComponent(knowledgeKindFilter)}` : ""}${businessTypeFilter ? `&business_type=${encodeURIComponent(businessTypeFilter)}` : ""}${moduleFilter ? `&module=${encodeURIComponent(moduleFilter)}` : ""}`;
    try {
      const data = await getJson<{results: SearchResult[]; semantic_status?: string}>(
        `/backend/v1/search?q=${encodeURIComponent(query)}&mode=hybrid&limit=12${repository}${filters}`
      );
      setSearchResults(data.results);
      setSemanticStatus(data.semantic_status || "available");
      setSearchScopeRepositoryId(section === "repositories" ? detail?.id || null : null);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "检索失败"); }
    finally { setBusy(false); }
  }

  async function searchRepositories(event: FormEvent) {
    event.preventDefault();
    const normalized = repositorySearchInput.trim();
    setRepositoryQuery(normalized);
    await changePage(page => loadRepositories(page, normalized), 1);
  }

  async function submitRepositoryScan(event: FormEvent, retryUrl?: string) {
    event.preventDefault();
    const sshUrl = retryUrl || scanSshUrl.trim();
    if (!sshUrl) return;
    setScanSubmitting(true); setScanError(""); setScanSubmission(null);
    try {
      const submitted = await postJson<ScanSubmission>("/backend/v1/scans", {ssh_url: sshUrl});
      setScanSubmission(submitted); setScanSshUrl("");
      await Promise.all([loadRepositories(1, repositoryQuery), loadTasks(1)]);
    } catch (reason) {
      setScanError(reason instanceof Error ? reason.message : "扫描任务提交失败");
    } finally { setScanSubmitting(false); }
  }

  const filteredDocuments = useMemo(
    () => detail?.documents.filter(document => document.kind === detailKind) || [],
    [detail, detailKind],
  );
  const selectedDocument = filteredDocuments.find(
    document => document.id === selectedDocumentId
  ) || filteredDocuments[0];
  const plannedSections = detail?.wiki_navigation?.sections || [];
  const succeeded = taskCounts.succeeded || 0;
  const failed = taskCounts.failed || 0;
  const repositoryRouteLoading = Boolean(
    route.repositoryId && (!detail || detail.id !== route.repositoryId)
  );

  return (
    <main className="shell">
      <aside className="sidebar">
        <div className="brand"><span className="brand-mark">S</span><div><strong>StellaWiki</strong><small>CODE INTELLIGENCE</small></div></div>
        <nav>
          {(["overview", "repositories", "chains", "tasks", "models"] as Section[]).map(item => (
            <button key={item} className={section === item ? "active" : ""} onClick={() => router.push(sectionPath(item))}>
              {{overview: "总览", repositories: "知识仓库", chains: "跨仓链路", tasks: "扫描任务", models: "模型监控"}[item]}
            </button>
          ))}
        </nav>
        <div className="sidebar-foot"><span className="live-dot"/> 内网试运行</div>
      </aside>

      <section className="workspace">
        <header className="topbar">
          <div><p className="eyebrow">INTERNAL ARCHITECTURE KNOWLEDGE</p><h1>架构知识工作台</h1></div>
          <button className="secondary" onClick={() => void refresh()}>刷新数据</button>
        </header>
        {error && <div className="alert">{error}</div>}
        {busy && <div className="loading">正在同步最新数据…</div>}

        {section === "overview" && <>
          <div className="metrics">
            <Metric label="知识仓库" value={repositoryPage.total}/>
            <Metric label="最近发布展示" value={overviewRepositories.length}/>
            <Metric label="成功任务" value={succeeded}/>
            <Metric label="模型调用" value={models.totals.calls || 0}/>
            <Metric label="确认跨仓边" value={chainCounts.confirmed || 0}/>
          </div>
          <form className="search" onSubmit={search}>
            <input value={query} onChange={event => setQuery(event.target.value)} placeholder="搜索接口、模块、数据表或自然语言问题"/>
            <button type="submit">混合检索</button>
          </form>
          <SearchFilters knowledgeKind={knowledgeKindFilter} onKnowledgeKind={setKnowledgeKindFilter} businessType={businessTypeFilter} onBusinessType={setBusinessTypeFilter} module={moduleFilter} onModule={setModuleFilter}/>
          {searchScopeRepositoryId === null && semanticStatus === "unavailable" && <p className="fact-reference-hint">向量检索暂不可用，当前显示关键词检索结果。</p>}
          {searchScopeRepositoryId === null && searchResults.length > 0 && <DocumentGrid documents={searchResults} showRepository/>}
          <div className="split">
            <Panel title="最近发布">{overviewRepositories.map(repo => <RepoRow key={repo.id} repo={repo} onOpen={openRepository}/>)}</Panel>
            <Panel title="任务健康度"><div className="health"><span>{tasks.length}</span><p>最近任务</p></div><div className="health-row"><span className="good">{succeeded} 成功</span><span className="bad">{failed} 失败</span></div></Panel>
          </div>
        </>}

        {section === "repositories" && (repositoryRouteLoading ? <div className="wiki-route-loading"><span/>正在加载仓库页面…</div> : !detail ? <>
          <div className="section-heading"><div><p className="eyebrow">KNOWLEDGE REPOSITORIES</p><h2>选择一个代码仓库开始阅读</h2><p>从已发布快照中浏览架构、模块、接口、数据关系和跨服务证据。</p></div><span>{repositoryPage.total} 个仓库</span></div>
          <section className="scan-launcher">
            <div><p className="eyebrow">START A SCAN</p><h3>提交代码仓库扫描</h3><p>输入已授权给 StellaWiki 只读密钥的 SSH 地址。仓库名称会从地址自动识别。</p></div>
            <form onSubmit={submitRepositoryScan}>
              <input type="text" value={scanSshUrl} onChange={event => setScanSshUrl(event.target.value)} placeholder="ssh://git@主机:端口/组织/仓库.git" aria-label="代码仓库 SSH 地址" disabled={scanSubmitting}/>
              <button type="submit" disabled={scanSubmitting || !scanSshUrl.trim()}>{scanSubmitting ? "正在提交…" : "开始扫描"}</button>
            </form>
            {scanSubmission && <div className="scan-submit-result"><span>任务 #{scanSubmission.task_id} 已提交，当前状态：{scanSubmission.status}</span><button type="button" onClick={() => router.push("/tasks")}>查看任务</button></div>}
            {scanError && <div className="scan-submit-error">提交失败：{scanError}</div>}
          </section>
          <form className="repository-search" onSubmit={searchRepositories}>
            <span aria-hidden="true">⌕</span>
            <input value={repositorySearchInput} onChange={event => setRepositorySearchInput(event.target.value)} placeholder="输入仓库名称，按回车搜索" aria-label="搜索知识仓库"/>
            {repositoryQuery && <button type="button" onClick={() => {setRepositorySearchInput(""); setRepositoryQuery(""); void changePage(page => loadRepositories(page, ""), 1);}}>清除</button>}
          </form>
          <div className="repository-catalog">{repositories.map(repo => <RepositoryCard key={repo.id} repo={repo} onOpen={openRepository}/>)}</div>
          {repositories.length === 0 && <div className="empty repository-empty">没有找到名称包含“{repositoryQuery}”的仓库</div>}
          <PaginationControls meta={repositoryPage} onChange={page => changePage(current => loadRepositories(current, repositoryQuery), page)}/>
        </> : <div className="wiki-shell">
          <aside className="wiki-navigation">
            <button className="wiki-back" onClick={() => router.push("/repositories")}>← 返回知识仓库</button>
            <div className="wiki-project">
              <span className="project-avatar">{repositoryLabel(detail).slice(0, 1).toUpperCase()}</span>
              <div><p>PROJECT WIKI</p><h2>{repositoryLabel(detail)}</h2><small>{detail.default_branch || "—"} · {shortCommit(detail.last_commit)}</small></div>
            </div>
            <div className="wiki-facts"><span><b>{detail.document_count || 0}</b> 篇知识</span><span><b>{detail.document_kinds?.["business-fact"] || 0}</b> 条业务候选事实</span></div>
            {detail.profile?.analysis_coverage && <div className="wiki-source"><span>源码分析覆盖</span>{Object.entries(detail.profile.analysis_coverage).map(([language, coverage]) => <strong key={language}>{language}：{coverage.files} 个文件，{coverage.status === "not_analyzed" ? "未分析" : coverage.status === "analyzed" ? "已分析常见静态写法" : "部分分析"}</strong>)}</div>}
            {detail.build_stats?.business_extraction && <div className="wiki-source"><span>事实抽取</span><strong>扫描 {detail.build_stats.business_extraction.scanned_files} 个文件，可处理 {detail.build_stats.business_extraction.eligible_files} 个，抽取 {detail.build_stats.business_extraction.extracted_facts} 条事实</strong><strong>显式流程事实：{(detail.build_stats.business_extraction.facts_by_type?.["process-step"] || 0) + (detail.build_stats.business_extraction.facts_by_type?.["process-transition"] || 0)} 条；重复片段 {detail.build_stats.business_extraction.duplicate_excerpts} 条</strong></div>}
            {detail.build_stats?.business_coverage && <div className="wiki-source"><span>业务页覆盖</span>{(["business-overview", "business-terms"] as const).map(kind => {
              const coverage = detail.build_stats?.business_coverage?.[kind];
              return coverage && <strong key={kind}>{kindLabels[kind]}：引用 {coverage.cited} / 候选 {coverage.eligible} 条；本次模型输入 {coverage.model_input} 条；{coverage.pages} 页（其中 {coverage.source_only_pages} 页仅列源码）</strong>;
            })}</div>}
            {detail.build_stats?.business_page_failures && Object.keys(detail.build_stats.business_page_failures).length > 0 && <div className="wiki-source"><span>业务页回退</span>{Object.entries(detail.build_stats.business_page_failures).map(([key, reason]) => <code key={key}>{key}: {reason}</code>)}</div>}
            {detail.build_stats?.wiki_page_fallbacks && detail.build_stats.wiki_page_fallbacks.length > 0 && <div className="wiki-source"><span>Wiki 页回退</span>{detail.build_stats.wiki_page_fallbacks.map(item => <code key={item.stable_key}>{item.stable_key}: {item.reason}</code>)}</div>}
            {(detail.build_stats?.degraded_reasons?.length || detail.build_stats?.business_generation_status === "degraded") && <p className="fact-reference-hint">本次扫描已降级发布：{detail.build_stats?.degraded_reasons?.map(reason => ({chat: "工程摘要生成失败", "wiki-plan": "Wiki 规划使用确定性回退", "wiki-page": "部分 Wiki 页面使用源码事实回退", "business-chat": "业务摘要生成失败或引用无效", embedding: "向量生成失败"})[reason] || reason).join("、") || "模型服务异常"}。已保留可定位的源码事实；若向量生成失败，请使用关键词检索。</p>}
            {detail.ssh_url && !!detail.build_stats?.degraded_reasons?.length && <div className="wiki-source">
              <button disabled={scanSubmitting} onClick={event => void submitRepositoryScan(event, detail.ssh_url)}>重试失败阶段</button>
              <span>{scanSubmitting ? "提交中…" : scanError || (scanSubmission?.repository_id === detail.id ? "任务 #" + scanSubmission.task_id + " 已提交，完成后请刷新" : "复用未变化且通过校验的结果")}</span>
            </div>}
            <div className="wiki-source"><span>源仓库</span><code>{detail.ssh_url || "—"}</code><span>发布时间</span><strong>{formatDate(detail.published_at)}</strong></div>
            <nav className="wiki-tree">
              <p>页面目录</p>
              {plannedSections.map((group, sectionIndex) => detail.wiki_navigation?.format === "business-wiki-v2" && group.id === "overview" ? <button key="planned-overview" className={`wiki-top-page ${selectedDocument?.stable_key === "wiki:overview:project-overview" ? "active" : ""}`} onClick={() => void selectWikiPage("wiki:overview:project-overview")}>1. 总览</button> : <details className="wiki-group generated-wiki-group" key={`planned-${group.id}`} open={group.id === "overview"}>
                <summary><span><strong>{detail.wiki_navigation?.format === "business-wiki-v2" ? `${sectionIndex + 1}. ${group.title}` : group.title}</strong><small>{detail.wiki_navigation?.format === "business-wiki-v2" ? "模块介绍与功能详情" : "已发布的 Wiki 页面"}</small></span><b>{group.pages.length}</b></summary>
                <div className="wiki-pages generated-wiki-pages">{group.pages.map((page, pageIndex) => {
                  const stableKey = `wiki:${group.id}:${page.id}`;
                  const label = detail.wiki_navigation?.format === "business-wiki-v2" && pageIndex > 0 ? `${sectionIndex + 1}.${pageIndex} ${page.title}` : page.title;
                  return <button key={stableKey} className={selectedDocument?.stable_key === stableKey ? "active" : ""} onClick={() => void selectWikiPage(stableKey)} title={page.objective}><i/> {label}</button>;
                })}</div>
              </details>)}
              {plannedSections.length > 0 && <p className="wiki-index-label">事实索引 · 核对来源</p>}
              {wikiSections.filter(group => group.id === "business" || group.kinds.some(kind => (detail.document_kinds?.[kind] || 0) > 0)).map(group => <details className="wiki-group" key={group.id}>
                <summary><span><strong>{group.title}</strong><small>{group.description}</small></span><b>{group.kinds.reduce((sum, kind) => sum + (detail.document_kinds?.[kind] || 0), 0)}</b></summary>
                <div className="wiki-kinds">{group.kinds.filter(kind => (detail.document_kinds?.[kind] || 0) > 0).map(kind => <div key={kind}>
                  <button className={detailKind === kind ? "active" : ""} onClick={() => selectFactKind(kind)}><span>{kindLabels[kind] || kind}</span><b>{detail.document_kinds?.[kind] || 0}</b></button>
                  {detailKind === kind && <div className="wiki-pages">{filteredDocuments.map(document => <button key={document.id} className={selectedDocument?.id === document.id ? "active" : ""} onClick={() => selectFactDocument(document)}><i/> {document.title}</button>)}</div>}
                </div>)}</div>
              </details>)}
            </nav>
            <PaginationControls meta={detail} onChange={page => loadRepositoryDetail(detail.id, detailKind, page)}/>
          </aside>
          <article className="wiki-reader">
            <form className="search wiki-search" onSubmit={search}>
              <input value={query} onChange={event => setQuery(event.target.value)} placeholder="在当前仓库搜索业务事实、接口或组件" aria-label="知识搜索关键词"/>
              <button type="submit">搜索</button>
            </form>
            <SearchFilters knowledgeKind={knowledgeKindFilter} onKnowledgeKind={setKnowledgeKindFilter} businessType={businessTypeFilter} onBusinessType={setBusinessTypeFilter} module={moduleFilter} onModule={setModuleFilter} modules={detail.profile?.modules || []}/>
            {searchScopeRepositoryId === detail.id && <section className="wiki-search-results"><h2>检索结果 <small>{searchResults.length} 条</small></h2>{semanticStatus === "unavailable" && <p>向量检索不可用，当前为关键词结果。</p>}{searchResults.length === 0 ? <p>没有匹配当前条件的知识。</p> : searchResults.map(item => <button key={`${item.kind}-${item.id}`} onClick={() => router.push(`/repositories/${item.repository_id}/facts/${encodeURIComponent(item.kind)}/${item.source_id || item.id}`)}><span>{kindLabels[item.kind] || item.kind}{item.business_type ? ` · ${item.business_type}` : ""}</span><strong>{item.title}</strong><small>{item.evidence?.[0]?.path || ""}:{item.evidence?.[0]?.line_start || "?"}</small></button>)}</section>}
            {selectedDocument ? <WikiArticle document={selectedDocument} repository={detail}/> : <div className="empty">该分类暂无已发布内容</div>}
          </article>
        </div>)}

        {section === "tasks" && <Panel title="扫描任务与失败范围">
          <div className="table-wrap"><table><thead><tr><th>任务</th><th>仓库</th><th>状态</th><th>扫描进度</th><th>模式 / 复用</th><th>尝试</th><th>分支 / Commit</th><th>扫描开始时间</th><th>最终更新时间</th><th>扫描耗时</th><th>错误摘要</th></tr></thead><tbody>{tasks.map(task => <tr key={task.id}><td>#{task.id}</td><td>{task.repository_display_name || task.repository_name}</td><td><span className={statusClass(task.status)}>{task.status}</span></td><td>{task.scan_progress?.total ? <>{scanPhaseLabels[task.scan_progress.phase || ""] || task.scan_progress.phase || "处理中"}<br/>{task.scan_progress.completed || 0}/{task.scan_progress.total} 步，剩余 {Math.max(0, task.scan_progress.total - (task.scan_progress.completed || 0))} 步{task.scan_progress.phase_calls ? ` · 本阶段 ${task.scan_progress.phase_calls} 次调用` : ""}</> : "旧任务无进度记录"}</td><td>{task.scan_mode || "—"}{task.reuse_stats && task.scan_mode === "incremental" ? ` / 摘要 ${task.reuse_stats.reused_summaries || 0}，向量 ${task.reuse_stats.reused_embeddings || 0}` : ""}</td><td>{task.attempts}/{task.max_attempts}</td><td>{task.branch || "—"} / <code>{shortCommit(task.commit_id)}</code></td><td>{formatDate(task.started_at)}</td><td>{formatDate(task.updated_at)}</td><td>{formatDuration(task.duration_seconds)}</td><td className="error-cell">{task.error_summary || "—"}</td></tr>)}</tbody></table></div>
          <PaginationControls meta={taskPage} onChange={page => changePage(loadTasks, page)}/>
        </Panel>}

        {section === "chains" && <>
          <div className="metrics">
            <Metric label="跨仓边" value={chainPage.total}/>
            <Metric label="已确认" value={chainCounts.confirmed || 0}/>
            <Metric label="候选 / 冲突" value={(chainCounts.candidate || 0) + (chainCounts.ambiguous || 0)}/>
            <Metric label="未解析" value={chainCounts.unresolved || 0}/>
          </div>
          <Panel title="证据可追溯的跨仓库调用链">
              <div className="table-wrap"><table><thead><tr><th>协议</th><th>调用仓库 / Commit</th><th>调用符号</th><th>操作</th><th>目标仓库 / Commit</th><th>目标符号</th><th>规则 / 置信度</th><th>双端证据</th></tr></thead><tbody>{chains.map(item => <tr key={item.id}><td>{item.protocol}</td><td>{item.caller_repository_display_name || item.caller_repository_name}<br/><code>{shortCommit(item.caller_commit)}</code></td><td>{item.caller_symbol}</td><td><code>{item.operation_key}</code></td><td>{item.callee_repository_display_name || item.callee_repository_name || "未解析"}<br/><code>{shortCommit(item.callee_commit)}</code></td><td>{item.callee_symbol || item.target}</td><td><span className={statusClass(item.match_status === "confirmed" ? "succeeded" : ["candidate", "ambiguous"].includes(item.match_status) ? "queued" : "failed")}>{item.match_status}</span><br/>{item.match_rule} / {item.confidence}</td><td><code>{item.caller_evidence?.path}:{item.caller_evidence?.line_start || "?"}</code><br/><code>{item.callee_evidence?.path || "—"}:{item.callee_evidence?.line_start || "?"}</code></td></tr>)}</tbody></table></div>
              <PaginationControls meta={chainPage} onChange={page => changePage(loadChains, page)}/>
          </Panel>
        </>}

        {section === "models" && <>
          <div className="metrics"><Metric label="总调用" value={models.totals.calls || 0}/><Metric label="失败" value={models.totals.failed || 0}/><Metric label="截断拦截" value={models.totals.truncated || 0}/><Metric label="平均耗时" value={`${models.totals.average_duration_ms || 0} ms`}/><Metric label="P95 耗时" value={`${models.totals.p95_duration_ms || 0} ms`}/></div>
          <Panel title="阶段统计"><div className="table-wrap"><table><thead><tr><th>阶段</th><th>类型</th><th>模型</th><th>状态</th><th>调用 / 截断</th><th>输入项</th><th>平均 / 最大耗时</th></tr></thead><tbody>{models.groups.map((group, index) => <tr key={index}><td>{group.phase}</td><td>{group.request_kind}</td><td>{group.model}</td><td><span className={statusClass(String(group.status))}>{group.status}</span></td><td>{group.calls} / {group.truncated || 0}</td><td>{group.input_items}</td><td>{group.average_duration_ms} / {group.maximum_duration_ms} ms</td></tr>)}</tbody></table></div></Panel>
          <Panel title="最近调用"><div className="table-wrap"><table><thead><tr><th>时间</th><th>仓库 / 任务</th><th>阶段</th><th>批次</th><th>Token（输入 / 输出 / 上限）</th><th>实测字符（输入 / 输出 / 推理）</th><th>结束原因</th><th>耗时</th><th>状态</th></tr></thead><tbody>{models.recent.map(call => <tr key={String(call.id)}><td>{formatDate(String(call.created_at))}</td><td>{call.repository_display_name || call.repository_name || "在线检索"} / {call.task_id ? `#${call.task_id}` : "—"}</td><td>{call.phase}</td><td>{call.input_items}</td><td>{call.input_tokens ?? "网关未提供"} / {call.output_tokens ?? "网关未提供"} / {call.max_output_tokens ?? "—"}</td><td>{call.input_characters ?? "—"} / {call.output_characters ?? "—"} / {call.reasoning_characters ?? "—"}</td><td>{call.finish_reason || (call.truncated ? "inferred-length" : "—")}</td><td>{call.duration_ms} ms</td><td><span className={statusClass(String(call.truncated ? "failed" : call.status))}>{call.truncated ? "truncated" : call.status}</span></td></tr>)}</tbody></table></div><PaginationControls meta={models} onChange={page => changePage(loadModels, page)}/></Panel>
        </>}
      </section>
    </main>
  );
}

function Metric({label, value}: {label: string; value: string | number}) { return <div className="metric"><p>{label}</p><strong>{value}</strong></div>; }
function Panel({title, children}: {title: string; children: ReactNode}) { return <section className="panel"><div className="panel-title"><h2>{title}</h2></div>{children}</section>; }
function PaginationControls({meta, onChange}: {meta: PageMeta; onChange: (page: number) => void | Promise<void>}) {
  const [targetPage, setTargetPage] = useState(String(meta.page));
  useEffect(() => setTargetPage(String(meta.page)), [meta.page]);

  function jump(event: FormEvent) {
    event.preventDefault();
    const requested = Number.parseInt(targetPage, 10);
    if (!Number.isFinite(requested)) { setTargetPage(String(meta.page)); return; }
    const page = Math.min(Math.max(requested, 1), Math.max(meta.total_pages, 1));
    setTargetPage(String(page));
    if (page !== meta.page) void onChange(page);
  }

  return <div className="pagination">
    <span className="pagination-summary">共 {meta.total} 条 · 第 {meta.page}/{meta.total_pages} 页</span>
    <div className="pagination-actions"><button disabled={meta.page <= 1} onClick={() => void onChange(meta.page - 1)}>上一页</button><button disabled={meta.page >= meta.total_pages} onClick={() => void onChange(meta.page + 1)}>下一页</button></div>
    <form className="pagination-jump" onSubmit={jump}><label>页码</label><input type="number" min="1" max={Math.max(meta.total_pages, 1)} value={targetPage} onChange={event => setTargetPage(event.target.value)} aria-label="输入页码"/><button type="submit">跳转</button></form>
  </div>;
}
function RepoRow({repo, onOpen}: {repo: Repository; onOpen: (repo: Repository) => void}) { return <button className="repo-row" onClick={() => void onOpen(repo)}><div><strong>{repositoryLabel(repo)}</strong><small>{repo.default_branch || "未扫描"} · {shortCommit(repo.last_commit)} · 最近扫描 {formatDate(repo.latest_task_at)}</small></div><div className="repo-right"><span className={statusClass(repo.latest_task_status)}>{repo.latest_task_status || "new"}</span><b>{repo.document_count || 0}</b></div></button>; }
function RepositoryCard({repo, onOpen}: {repo: Repository; onOpen: (repo: Repository) => void}) { return <button className="repository-card" onClick={() => void onOpen(repo)}><div className="repository-card-head"><span className="project-avatar">{repositoryLabel(repo).slice(0, 1).toUpperCase()}</span><span className={statusClass(repo.latest_task_status)}>{repo.latest_task_status || "new"}</span></div><h3>{repositoryLabel(repo)}</h3><p>{repo.ssh_url || "尚未配置源码地址"}</p><time>最近扫描：{formatDate(repo.latest_task_at)}</time><div><span>{repo.default_branch || "未扫描"}</span><code>{shortCommit(repo.last_commit)}</code><b>{repo.document_count || 0} 篇</b></div></button>; }
function SearchFilters({knowledgeKind, onKnowledgeKind, businessType, onBusinessType, module, onModule, modules = []}: {knowledgeKind: string; onKnowledgeKind: (value: string) => void; businessType: string; onBusinessType: (value: string) => void; module: string; onModule: (value: string) => void; modules?: string[]}) {
  return <div className="search-filters">
    <label>知识类型<select value={knowledgeKind} onChange={event => onKnowledgeKind(event.target.value)}><option value="">全部</option>{Object.entries(kindLabels).filter(([kind]) => kind !== "wiki-plan").map(([kind, label]) => <option key={kind} value={kind}>{label}</option>)}</select></label>
    <label>业务事实类型<select value={businessType} onChange={event => onBusinessType(event.target.value)}><option value="">全部</option>{["document-statement", "explicit-comment", "enum-value", "constant", "validation", "model-field", "test-assertion", "process-transition", "process-step"].map(kind => <option key={kind} value={kind}>{kind}</option>)}</select></label>
    <label>模块<input value={module} onChange={event => onModule(event.target.value)} list="knowledge-search-modules" placeholder="全部模块"/><datalist id="knowledge-search-modules">{modules.map(name => <option key={name} value={name}/>)}</datalist></label>
  </div>;
}
function WikiArticle({document, repository}: {document: Document; repository: RepositoryDetail}) {
  const router = useRouter();
  const references = document.references || [];
  const pageSection = repository.wiki_navigation?.sections?.find(section => document.stable_key.startsWith(`wiki:${section.id}:`));
  function openCitation(number: number) {
    if (!references.some(item => item.number === number)) return;
    const panel = window.document.getElementById(`fact-panel-${document.id}`) as HTMLDetailsElement | null;
    const target = window.document.getElementById(`fact-${document.id}-${number}`) as HTMLDetailsElement | null;
    if (panel && target) {
      panel.open = true;
      target.open = true;
      requestAnimationFrame(() => target.scrollIntoView({behavior: "smooth", block: "center"}));
    }
  }
  return <>
  <header className="article-head"><div><p className="eyebrow">{pageSection ? `${pageSection.title} / ${repository.wiki_navigation?.format?.startsWith("business-wiki-") ? "业务 Wiki" : "工程 Wiki"}` : kindLabels[document.kind] || document.kind}</p><h1>{document.title}</h1><p>{repositoryLabel(repository)} · {repository.default_branch || "—"} · {shortCommit(repository.last_commit)}</p></div><span>{document.kind !== "wiki-page" ? "已发布" :
    (
      repository.build_stats?.wiki_page_sources?.[document.stable_key] === "reused" ? "AI 生成 · 已复用" :
      repository.build_stats?.wiki_page_sources?.[document.stable_key] === "fallback" || repository.build_stats?.business_wiki_page_failures?.some(item => item.stable_key === document.stable_key) ? "源码回退" :
      repository.build_stats?.wiki_page_sources?.[document.stable_key] === "model" ? "AI 生成" : "来源未标注")}</span></header>
  {document.evidence?.length > 0 && <details className="source-panel"><summary>相关源码证据 <b>{document.evidence.length}</b></summary><div>{document.evidence.map((item, index) => <code key={index}>{item.path}:{item.line_start || "?"}{item.line_end && item.line_end !== item.line_start ? `-${item.line_end}` : ""}</code>)}</div></details>}
  {references.length > 0 && <p className="fact-reference-hint">点击正文中的 [F1] 等编号，可查看对应事实原文和源码位置。</p>}
  {document.kind === "business-fact" ? <><p className="fact-reference-hint">候选事实仅展示仓库原文，不代表经确认的业务规则或正式口径。来源：{document.source_type || "—"} · 模块：{document.module || "—"}{document.process_group ? ` · 流程组：${document.process_group}` : ""}</p><div className="fact-reference-panel"><pre>{document.content}</pre></div></> : <div className="article-content"><WikiContent content={document.content} onCitation={openCitation}/></div>}
  {(document.aliases || []).length > 0 && <section className="knowledge-related"><h2>源码明确写出的别名</h2>{document.aliases?.map((item, index) => <p key={`${item.fact_key}-${index}`}>{item.term} → {item.alias} <code>{item.path}:{item.line_start}</code></p>)}</section>}
  {references.length > 0 && <details className="fact-reference-panel" id={`fact-panel-${document.id}`}><summary>事实编号对照 <b>{references.length}</b></summary><div>{references.map(item => <details key={item.number} id={`fact-${document.id}-${item.number}`}><summary>[F{item.number}] {item.title} <small>{kindLabels[item.kind] || item.kind}</small></summary><div><p>事实索引键：<code>{item.stable_key}</code></p><pre>{item.content}</pre><p>源码位置：</p>{item.evidence.length > 0 ? <div className="fact-reference-evidence">{item.evidence.map((source, index) => <code key={index}>{source.path}:{source.line_start || "?"}{source.line_end && source.line_end !== source.line_start ? `-${source.line_end}` : ""}</code>)}</div> : <p>无行级证据</p>}</div></details>)}</div></details>}
  {(document.related || []).length > 0 && <section className="knowledge-related"><h2>关联知识 <small>{document.related?.length}</small></h2><p>仅表示同一源码位置或邻近行的证据关联，不推断业务调用关系。</p>{document.related?.map(item => <button key={`${item.target_kind}-${item.target_key}`} onClick={() => router.push(`/repositories/${repository.id}/facts/${encodeURIComponent(item.target_kind)}/${item.target_id}`)}><span>{kindLabels[item.target_kind] || item.target_kind} · {{"same-source-line": "同一源码行", "same-file-nearby": "同文件邻近", "cites-linked-fact": "页面引用的事实关联"}[item.relation_kind] || item.relation_kind}</span><strong>{item.target_title}</strong><small>{item.business_evidence.path}:{item.business_evidence.line_start} ↔ {item.technical_evidence.path}:{item.technical_evidence.line_start}</small></button>)}</section>}
  {document.kind === "repository-summary" && <RepositoryKnowledgeMap repository={repository}/>}
  <footer className="article-footer">内容生成自 Commit <code>{repository.last_commit || "—"}</code>，所有结论应以关联源码证据为准。</footer>
</>; }
function RepositoryKnowledgeMap({repository}: {repository: RepositoryDetail}) { return <section className="knowledge-map">
  <p className="eyebrow">KNOWLEDGE MAP</p><h2>项目知识结构</h2>
  <p>以下说明只使用当前 Commit 的确定性扫描计数与已发布文档，不根据命名猜测业务语义。选择左侧二级页面，可继续核对对应源码证据。</p>
  <RepositoryEvidenceOverview repository={repository}/>
  <div className="knowledge-map-grid">{wikiSections.map(section => {
    const count = section.kinds.reduce((sum, kind) => sum + (repository.document_kinds?.[kind] || 0), 0);
    if (!count) return null;
    return <article key={section.id}><span>{count}</span><h3>{section.title}</h3><p>{section.description}</p><small>{section.kinds.filter(kind => (repository.document_kinds?.[kind] || 0) > 0).map(kind => kindLabels[kind] || kind).join(" · ")}</small></article>;
  })}</div>
</section>; }
function RepositoryEvidenceOverview({repository}: {repository: RepositoryDetail}) {
  const counts = repository.document_kinds || {};
  const modules = repository.profile?.modules || [];
  const moduleNames = modules.slice(0, 6).join("、");
  const remainingModules = Math.max(modules.length - 6, 0);
  const architectureCount = (counts["module-summary"] || 0) + (counts.component || 0) + (counts.relation || 0);
  const capabilityCount = (counts["http-endpoint"] || 0) + (counts["rpc-endpoint"] || 0) + (counts["message-endpoint"] || 0);
  const integrationCount = counts["remote-call"] || 0;
  const sqlCount = counts.sql || 0;
  return <div className="evidence-overview">
    <article><p className="eyebrow">ARCHITECTURE</p><h3>架构设计与边界</h3><p>当前快照覆盖 <strong>{counts["module-summary"] || modules.length}</strong> 个模块摘要、<strong>{counts.component || 0}</strong> 个组件和 <strong>{counts.relation || 0}</strong> 条仓库内关系，共形成 <strong>{architectureCount}</strong> 条架构知识记录。</p>{moduleNames && <small>已识别模块：{moduleNames}{remainingModules ? `，另有 ${remainingModules} 个` : ""}。模块职责以左侧“模块”页面及其源码证据为准。</small>}</article>
    <article><p className="eyebrow">INTERACTION</p><h3>组件交互与外部集成</h3><p>内部调用关系 <strong>{counts.relation || 0}</strong> 条，跨服务远程调用 <strong>{integrationCount}</strong> 条。可分别进入“调用关系”和“远程调用”，查看调用两端、协议目标及定位证据。</p><small>关系方向来自静态解析结果；无法确认的动态调用不会被描述为已确定链路。</small></article>
    <article><p className="eyebrow">CAPABILITIES</p><h3>核心功能入口</h3><p>已发布 <strong>{counts["http-endpoint"] || 0}</strong> 个 HTTP 接口、<strong>{counts["rpc-endpoint"] || 0}</strong> 个 RPC 端点和 <strong>{counts["message-endpoint"] || 0}</strong> 个消息端点，共 <strong>{capabilityCount}</strong> 个可核验能力入口。</p><small>功能边界依据端点声明组织，不会从类名或接口名推断未在源码中出现的业务流程。</small></article>
    <article><p className="eyebrow">DATA FLOW</p><h3>数据流与持久化</h3><p>当前快照保存 <strong>{sqlCount}</strong> 条 SQL / 数据关系记录，并将消息端点与远程调用作为跨边界数据流证据单独呈现。</p><small>点击“数据关系”“消息端点”或“远程调用”可逐项追溯文件和行号。</small></article>
  </div>;
}
function InlineMarkup({text, onCitation}: {text: string; onCitation?: (number: number) => void}) { return <>{text.split(/(\*\*[^*]+\*\*|`[^`]+`|\[F\d+\])/g).filter(Boolean).map((part, index) => {
  if (part.startsWith("**") && part.endsWith("**")) return <strong key={index}>{part.slice(2, -2)}</strong>;
  if (part.startsWith("`") && part.endsWith("`")) return <code key={index}>{part.slice(1, -1)}</code>;
  const citation = part.match(/^\[F([1-9]\d*)\]$/);
  if (citation && onCitation) return <button type="button" className="fact-citation" key={index} onClick={() => onCitation(Number(citation[1]))}>{part}</button>;
  return <span key={index}>{part}</span>;
})}</>; }
function WikiContent({content, onCitation}: {content: string; onCitation?: (number: number) => void}) {
  const lines = content.split(/\r?\n/); const blocks: ReactNode[] = [];
  for (let index = 0; index < lines.length; index += 1) {
    const text = lines[index].trim();
    if (!text) { blocks.push(<div className="article-space" key={index}/>); continue; }
    const fence = text.match(/^```([\w-]*)$/);
    if (fence) {
      const language = fence[1].toLowerCase(); const code: string[] = [];
      index += 1;
      while (index < lines.length && lines[index].trim() !== "```") { code.push(lines[index]); index += 1; }
      const value = code.join("\n").trim();
      blocks.push(language === "mermaid"
        ? <MermaidDiagram chart={value} key={`diagram-${index}`}/>
        : <div className="article-code" key={`code-${index}`}><span>{language || "text"}</span><pre><code>{value}</code></pre></div>);
      continue;
    }
    if (text.includes("|") && lines[index + 1]?.includes("|") && lines[index + 1].includes("---")) {
      const rows: string[][] = [];
      const cells = (value: string) => value.replace(/^\||\|$/g, "").split("|").map(cell => cell.trim());
      const headers = cells(text); index += 2;
      while (index < lines.length && lines[index].includes("|")) { rows.push(cells(lines[index])); index += 1; }
      index -= 1;
      blocks.push(<div className="article-table" key={`table-${index}`}><table><thead><tr>{headers.map((header, cell) => <th key={cell}><InlineMarkup text={header} onCitation={onCitation}/></th>)}</tr></thead><tbody>{rows.map((row, rowIndex) => <tr key={rowIndex}>{row.map((cell, cellIndex) => <td key={cellIndex}><InlineMarkup text={cell} onCitation={onCitation}/></td>)}</tr>)}</tbody></table></div>);
      continue;
    }
    if (text.startsWith("### ")) { blocks.push(<h3 key={index}><InlineMarkup text={text.slice(4)} onCitation={onCitation}/></h3>); continue; }
    if (text.startsWith("## ")) { blocks.push(<h2 key={index}><InlineMarkup text={text.slice(3)} onCitation={onCitation}/></h2>); continue; }
    if (text.startsWith("# ")) { blocks.push(<h2 key={index}><InlineMarkup text={text.slice(2)} onCitation={onCitation}/></h2>); continue; }
    const ordered = text.match(/^(\d+)\.\s+(.*)$/);
    if (ordered) { blocks.push(<div className="article-list numbered" key={index}><b>{ordered[1]}</b><span><InlineMarkup text={ordered[2]} onCitation={onCitation}/></span></div>); continue; }
    if (/^[-*] /.test(text)) { blocks.push(<div className="article-list" key={index}><i/><span><InlineMarkup text={text.slice(2)} onCitation={onCitation}/></span></div>); continue; }
    blocks.push(<p key={index}><InlineMarkup text={text} onCitation={onCitation}/></p>);
  }
  return <>{blocks}</>;
}
function DocumentGrid({documents, showRepository = false}: {documents: Document[] | SearchResult[]; showRepository?: boolean}) { return <div className="document-grid">{documents.map(document => <article className="document" key={document.id}><div className="document-kind">{kindLabels[document.kind] || document.kind}{showRepository && "repository_name" in document ? ` · ${document.repository_name}` : ""}</div><h3>{document.title}</h3><p>{document.content}</p>{document.evidence?.length > 0 && <div className="evidence">{document.evidence.slice(0, 4).map((item, index) => <code key={index}>{item.path}:{item.line_start || "?"}</code>)}</div>}</article>)}</div>; }
