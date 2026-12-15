"""M4 layered knowledge documents, checksums and embedding batches."""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections import Counter
from dataclasses import asdict, dataclass, field, replace
from typing import Any

from stellawiki.model_client import ModelClient, SummaryTruncatedError


@dataclass
class KnowledgeDocument:
    kind: str
    stable_key: str
    title: str
    content: str
    evidence: list[dict[str, Any]] = field(default_factory=list)
    references: list[dict[str, Any]] = field(default_factory=list)
    embedding: list[float] = field(default_factory=list)
    source_hash: str = ""
    embedding_hash: str = ""

    def checksum_payload(self) -> dict[str, Any]:
        return asdict(self)


def snapshot_checksum(repository_id: int, commit: str,
                      documents: list[KnowledgeDocument],
                      metadata: dict[str, Any] | None = None) -> str:
    payload = {
        "repository_id": repository_id,
        "commit": commit,
        "metadata": metadata or {},
        "documents": [document.checksum_payload() for document in documents],
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class KnowledgeBuilder:
    def __init__(self, client: ModelClient, batch_size: int | None = None,
                 cache: dict[str, KnowledgeDocument] | None = None,
                 summary_input_chars: int | None = None,
                 module_summary_max_tokens: int | None = None,
                 repository_summary_max_tokens: int | None = None,
                 wiki_plan_max_tokens: int | None = None,
                 wiki_page_max_tokens: int | None = None,
                 wiki_page_limit: int | None = None,
                 wiki_page_minimum: int | None = None) -> None:
        self.client = client
        self.batch_size = batch_size or int(os.getenv("EMBEDDING_BATCH_SIZE", "16"))
        self.cache = cache or {}
        self.summary_input_chars = summary_input_chars or int(
            os.getenv("SUMMARY_INPUT_MAX_CHARS", "6000")
        )
        self.module_summary_max_tokens = module_summary_max_tokens or int(
            os.getenv("MODULE_SUMMARY_MAX_TOKENS", "2400")
        )
        self.repository_summary_max_tokens = repository_summary_max_tokens or int(
            os.getenv("REPOSITORY_SUMMARY_MAX_TOKENS", "2400")
        )
        self.wiki_plan_max_tokens = wiki_plan_max_tokens or int(
            os.getenv("WIKI_PLAN_MAX_TOKENS", "1800")
        )
        self.wiki_page_max_tokens = wiki_page_max_tokens or int(
            os.getenv("WIKI_PAGE_MAX_TOKENS", "4800")
        )
        self.wiki_page_limit = wiki_page_limit or int(
            os.getenv("WIKI_PAGE_LIMIT", "12")
        )
        self.wiki_page_minimum = wiki_page_minimum or int(
            os.getenv("WIKI_PAGE_MINIMUM", "4")
        )
        self.wiki_input_chars = int(os.getenv("WIKI_PAGE_INPUT_MAX_CHARS", "16000"))
        self.stats: dict[str, Any] = {}
        if self.batch_size < 1:
            raise ValueError("embedding batch size must be positive")
        if min(
            self.summary_input_chars, self.module_summary_max_tokens,
            self.repository_summary_max_tokens, self.wiki_plan_max_tokens,
            self.wiki_page_max_tokens,
            self.wiki_page_limit, self.wiki_page_minimum, self.wiki_input_chars,
        ) < 1:
            raise ValueError("summary limits must be positive")
        if self.wiki_page_minimum > self.wiki_page_limit:
            raise ValueError("wiki page minimum cannot exceed its limit")

    async def build(self, repository_name: str, branch: str, commit: str,
                    profile: dict[str, Any], *, embed: bool = True,
                    build_wiki: bool = True) -> list[KnowledgeDocument]:
        self.stats = {
            "total_documents": 0,
            "generated_summaries": 0,
            "reused_summaries": 0,
            "generated_embeddings": 0,
            "reused_embeddings": 0,
            "embedding_requests": 0,
            "summary_requests": 0,
            "digest_summaries": 0,
            "generated_wiki_pages": 0,
            "reused_wiki_pages": 0,
            "wiki_page_budget": 0,
            "wiki_plan_fallback_reason": None,
            "wiki_plan_invalid_reason": None,
            "wiki_plan_repair_attempted": False,
            "wiki_plan_repair_succeeded": False,
            "wiki_page_fallbacks": [],
        }
        documents = self._fact_documents(profile)
        modules = profile.get("modules") or ["."]
        module_summaries: list[KnowledgeDocument] = []
        self.completed_modules = module_summaries
        for module in modules:
            facts = self._module_facts(module, profile)
            summary_facts = self._without_evidence(facts)
            evidence = self._evidence_from_facts(facts)
            stable_key = f"module:{module}"
            source_hash = self._fingerprint({
                "kind": "module-summary", "module": module, "facts": summary_facts,
            })
            cached = self._cached_summary(stable_key, source_hash, evidence)
            if cached is not None:
                module_summaries.append(cached)
                self.stats["reused_summaries"] += 1
            else:
                summary = await self._summarize_module(module, summary_facts)
                module_summaries.append(KnowledgeDocument(
                    kind="module-summary",
                    stable_key=stable_key,
                    title=f"模块 {module}",
                    content=summary,
                    evidence=evidence,
                    source_hash=source_hash,
                ))
                self.stats["generated_summaries"] += 1
        documents.extend(module_summaries)
        repository_input = [
            {"module": item.stable_key.removeprefix("module:"), "summary": item.content}
            for item in module_summaries
        ]
        repository_source_hash = self._fingerprint({
            "kind": "repository-summary", "repository": repository_name,
            "branch": branch, "modules": repository_input,
        })
        repository_evidence = [
            evidence for item in module_summaries for evidence in item.evidence
        ]
        cached_repository = self._cached_summary(
            "repository", repository_source_hash, repository_evidence
        )
        if cached_repository is not None:
            documents.append(cached_repository)
            self.stats["reused_summaries"] += 1
        else:
            repository_summary = await self._summarize_repository(
                repository_name, branch, commit, repository_input
            )
            documents.append(KnowledgeDocument(
                kind="repository-summary",
                stable_key="repository",
                title=f"仓库 {repository_name}",
                content=repository_summary,
                evidence=repository_evidence,
                source_hash=repository_source_hash,
            ))
            self.stats["generated_summaries"] += 1
        if build_wiki:
            documents.extend(await self._build_wiki(
                repository_name, branch, commit, profile, documents
            ))
        documents = self._deduplicate(documents)
        documents.sort(key=lambda item: (item.kind, item.stable_key))
        for document in documents:
            if not document.source_hash:
                document.source_hash = self._fingerprint({
                    "kind": document.kind,
                    "stable_key": document.stable_key,
                    "title": document.title,
                    "content": document.content,
                    "evidence": document.evidence,
                })
            document.embedding_hash = self._fingerprint(
                f"{document.title}\n{document.content}"
            )
        if embed:
            await self._embed(documents)
        self.stats["total_documents"] = len(documents)
        return documents

    async def _call_summary(self, prompt: str, phase: str,
                            max_tokens: int) -> str:
        self.stats["summary_requests"] += 1
        return await self.client.summarize(
            prompt, phase=phase, max_tokens=max_tokens
        )

    async def _summarize_module(self, module: str,
                                facts: dict[str, Any]) -> str:
        encoded = json.dumps(facts, ensure_ascii=False)
        if len(encoded) > self.summary_input_chars:
            payload = self._module_digest(module, facts)
            self.stats["digest_summaries"] += 1
            label = "确定性结构摘要（完整逐项事实已保存为独立知识文档）"
        else:
            payload = facts
            label = "确定性事实"
        return await self._call_summary(
            f"模块：{module}\n{label}：\n" +
            json.dumps(payload, ensure_ascii=False) +
            "\n请生成不超过 1200 个中文字符的模块职责与结构摘要；"
            "必须保留覆盖数量，不要逐条复述代表样例。"
            "analysis_coverage 标为 not_analyzed 的语言只能写未分析，不能写确认有 0 个组件或接口。",
            "module-summary", self.module_summary_max_tokens,
        )

    async def _summarize_repository(
        self, repository_name: str, branch: str, commit: str,
        module_summaries: list[dict[str, str]],
    ) -> str:
        prefix = f"仓库：{repository_name}\n分支：{branch}\nCommit：{commit}"
        encoded = json.dumps(module_summaries, ensure_ascii=False)
        if len(encoded) > self.summary_input_chars:
            payload = self._repository_digest(module_summaries)
            self.stats["digest_summaries"] += 1
            label = "模块摘要索引（完整模块摘要已保存为独立知识文档）"
        else:
            payload = module_summaries
            label = "模块摘要"
        return await self._call_summary(
            prefix + f"\n{label}：\n" + json.dumps(payload, ensure_ascii=False) +
            "\n请生成不超过 1800 个中文字符、可直接作为工程 Wiki 阅读的仓库级摘要。"
            "依次使用 Markdown 二级标题：项目概述、架构设计与组件交互、核心功能、"
            "数据流与外部集成。每一节必须引用输入中真实存在的模块名称、能力或覆盖数量；"
            "不得根据名称猜测业务含义，不得补写输入中不存在的调用方向、数据流或组件职责；"
            "证据不足时明确写‘当前静态证据不足以确认’；未分析的语言必须写‘未分析’，"
            "不能把缺少事实表述为确认有 0 个组件或接口。完整逐项事实由独立知识文档承载。",
            "repository-summary", self.repository_summary_max_tokens,
        )

    async def _build_wiki(
        self, repository_name: str, branch: str, commit: str,
        profile: dict[str, Any], source_documents: list[KnowledgeDocument],
    ) -> list[KnowledgeDocument]:
        """Compose a small, evidence-grounded wiki on top of deterministic facts."""
        usable = [
            document for document in source_documents
            if document.kind not in {"wiki-plan", "wiki-page"}
        ]
        complexity = self._wiki_complexity(profile, usable)
        page_budget = complexity["page_budget"]
        self.stats["wiki_page_budget"] = page_budget
        plan_input = self._wiki_plan_input(
            repository_name, profile, usable, complexity
        )
        plan_hash = self._fingerprint({
            "kind": "wiki-plan", "version": 4, "input": plan_input,
        })
        cached_plan = self._cached_summary("wiki-plan", plan_hash, [])
        if cached_plan is not None:
            plan = self._parse_wiki_plan(
                cached_plan.content, usable, page_budget
            )
        else:
            try:
                raw_plan = await self._call_summary(
                    self._wiki_plan_prompt(repository_name, plan_input),
                    "wiki-plan", self.wiki_plan_max_tokens,
                )
            except RuntimeError as exc:
                self.stats["wiki_plan_fallback_reason"] = type(exc).__name__
                raw_plan = ""
            plan = self._parse_wiki_plan(raw_plan, usable, page_budget)
            if self.stats["wiki_plan_fallback_reason"] == "InvalidPlan":
                self.stats["wiki_plan_repair_attempted"] = True
                try:
                    repaired = await self._call_summary(
                        self._wiki_plan_prompt(repository_name, plan_input)
                        + "\n上一次输出未通过结构或源码证据校验。请重新生成：顶层必须是"
                        "含 sections 数组的 JSON 对象，必须包含 id 为 overview 的章节；"
                        "每页 document_kinds 只能使用上方 document_counts 中存在的类型，"
                        "页面要有可定位的源码事实。只返回 JSON 对象。",
                        "wiki-plan", self.wiki_plan_max_tokens,
                    )
                except RuntimeError as exc:
                    self.stats["wiki_plan_repair_error"] = type(exc).__name__
                else:
                    self.stats["wiki_plan_fallback_reason"] = None
                    repaired_plan = self._parse_wiki_plan(
                        repaired, usable, page_budget
                    )
                    if self.stats["wiki_plan_fallback_reason"] is None:
                        self.stats["wiki_plan_repair_succeeded"] = True
                        plan = repaired_plan
        plan_document = KnowledgeDocument(
            kind="wiki-plan", stable_key="wiki-plan", title="Wiki 页面规划",
            content=json.dumps(plan, ensure_ascii=False, sort_keys=True),
            source_hash=(
                self._fingerprint({"plan": plan_hash, "fallback": True})
                if self.stats["wiki_plan_fallback_reason"] else plan_hash
            ),
        )

        output = [plan_document]
        for page in self._wiki_pages(plan):
            selected = self._retrieve_wiki_sources(page, usable)
            if not selected:
                continue
            evidence = self._document_evidence(selected)
            source_hash = self._fingerprint({
                "kind": "wiki-page", "version": 6, "page": page,
                "sources": [
                    {
                        "stable_key": item.stable_key,
                        "source_hash": item.source_hash or self._fingerprint({
                            "title": item.title, "content": item.content,
                            "evidence": item.evidence,
                        }),
                    }
                    for item in selected
                ],
            })
            stable_key = f"wiki:{page['section_id']}:{page['id']}"
            cached = self._cached_summary(stable_key, source_hash, evidence)
            if cached is not None:
                output.append(cached)
                self.stats["reused_wiki_pages"] += 1
                continue
            try:
                content = await self._call_summary(
                    self._wiki_page_prompt(
                        repository_name, branch, commit, page, selected
                    ),
                    "wiki-page", self.wiki_page_max_tokens,
                )
            except SummaryTruncatedError:
                retry_sources = selected[:max(1, len(selected) // 2)]
                try:
                    content = await self._call_summary(
                        self._wiki_page_prompt(
                            repository_name, branch, commit, page, retry_sources
                        ) + "\n请优先保证结论完整，仅写最重要的 6 条结论，正文不超过 1200 个中文字符。",
                        "wiki-page", self.wiki_page_max_tokens,
                    )
                    selected = retry_sources
                    evidence = self._document_evidence(selected)
                    source_hash = self._fingerprint({
                        "page": source_hash, "short_retry": True,
                    })
                    self.stats.setdefault("wiki_page_short_retries", []).append(stable_key)
                except RuntimeError as exc:
                    self.stats["wiki_page_fallbacks"].append({
                        "stable_key": stable_key, "reason": type(exc).__name__,
                    })
                    content = self._fallback_wiki_page(selected)
                    source_hash = self._fingerprint({"page": source_hash, "fallback": True})
            except RuntimeError as exc:
                self.stats["wiki_page_fallbacks"].append({
                    "stable_key": stable_key, "reason": type(exc).__name__,
                })
                content = self._fallback_wiki_page(selected)
                source_hash = self._fingerprint({
                    "page": source_hash, "fallback": True,
                })
            references = self._wiki_page_references(content, selected)
            output.append(KnowledgeDocument(
                kind="wiki-page", stable_key=stable_key, title=page["title"],
                content=content, evidence=evidence, references=references,
                source_hash=source_hash,
            ))
            self.stats["generated_wiki_pages"] += 1
        return output

    def _fallback_wiki_page(
        self, documents: list[KnowledgeDocument],
    ) -> str:
        """Keep a failed page navigable using only cited source records."""
        facts = self._wiki_prompt_facts(documents)
        lines = [
            "## 可核对的源码事实", "",
            "本页自动生成未完成，以下列出已有的源码知识记录。", "",
        ]
        for number, (document, _) in enumerate(facts[:8], start=1):
            lines.append(f"- [F{number}] {document.title}（{document.kind}）")
        lines.extend(["", "## 证据边界", "", "请打开引用核对原始记录。"])
        return "\n".join(lines)

    @staticmethod
    def _wiki_plan_input(
        repository_name: str, profile: dict[str, Any],
        documents: list[KnowledgeDocument], complexity: dict[str, int],
    ) -> dict[str, Any]:
        counts = Counter(document.kind for document in documents)
        return {
            "repository": repository_name,
            "languages": profile.get("languages", {}),
            "frameworks": profile.get("frameworks", []),
            "modules": profile.get("modules", []),
            "document_counts": dict(sorted(counts.items())),
            "knowledge_complexity": complexity,
            "representative_documents": [
                {"kind": item.kind, "title": item.title}
                for item in documents[:40]
            ],
        }

    def _wiki_plan_prompt(self, repository_name: str,
                          plan_input: dict[str, Any]) -> str:
        page_budget = plan_input["knowledge_complexity"]["page_budget"]
        return (
            f"请为仓库 {repository_name} 规划一套工程 Wiki。只能依据下面的确定性知识索引，"
            f"不要根据仓库名、类名或行业惯例猜测业务。最多规划 {page_budget} 个页面，通常不少于 "
            f"{self.wiki_page_minimum} 个，但不得为凑数创建没有证据的页面。页面应覆盖实际有证据的"
            "项目概述、系统架构、组件交互、核心功能、数据流或外部集成；没有相应事实时不要创建页面。"
            "如果索引中存在 remote-call、RPC consumer 或消息 producer，必须规划外部系统集成页面，"
            "明确区分出站调用与入站服务。"
            "只返回 JSON，不要 Markdown。JSON 格式为："
            '{"sections":[{"id":"overview|architecture|features|data|integration",'
            '"title":"中文章节名","pages":[{"id":"lowercase-hyphen-id",'
            '"title":"中文页面名","objective":"该页要回答的问题",'
            '"document_kinds":["repository-summary"]}]}]}。'
            "document_kinds 只能从输入 document_counts 中选择，每页 1 到 4 类。\n"
            f"确定性知识索引：\n{json.dumps(plan_input, ensure_ascii=False)}"
        )

    def _parse_wiki_plan(
        self, raw: str, documents: list[KnowledgeDocument], page_limit: int,
    ) -> dict[str, Any]:
        available = {document.kind for document in documents}
        invalid_reason = "invalid-json"
        try:
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip())
            start, end = cleaned.find("{"), cleaned.rfind("}")
            value = json.loads(cleaned[start:end + 1])
            invalid_reason = "invalid-root"
            if not isinstance(value, dict):
                raise ValueError("wiki plan root must be an object")
            invalid_reason = "no-valid-overview"
            sections = self._normalize_wiki_sections(
                value.get("sections"), available, page_limit
            )
            if not sections:
                raise ValueError("wiki plan has no valid overview section")
            invalid_reason = "no-evidence-backed-pages"
            sections = self._validate_wiki_sections(
                sections, documents, page_limit
            )
            if sections:
                sections = self._ensure_outbound_integration_page(
                    sections, documents, page_limit
                )
                return {"version": 2, "sections": sections}
        except (AttributeError, json.JSONDecodeError, TypeError, ValueError):
            self.stats["wiki_plan_invalid_reason"] = invalid_reason
        else:
            self.stats["wiki_plan_invalid_reason"] = invalid_reason
        if self.stats.get("wiki_plan_fallback_reason") is None:
            self.stats["wiki_plan_fallback_reason"] = "InvalidPlan"
        fallback = self._fallback_wiki_sections(available)
        sections = self._validate_wiki_sections(
            fallback, documents, page_limit
        )
        return {
            "version": 2,
            "sections": self._ensure_outbound_integration_page(
                sections, documents, page_limit
            ),
        }

    @staticmethod
    def _ensure_outbound_integration_page(
        sections: list[dict[str, Any]], documents: list[KnowledgeDocument],
        page_limit: int,
    ) -> list[dict[str, Any]]:
        """Guarantee a visible page whenever deterministic outbound facts exist."""
        outbound_kinds: list[str] = []
        if any(document.kind == "remote-call" for document in documents):
            outbound_kinds.append("remote-call")
        if any(
            document.kind == "rpc-endpoint"
            and document.title.lower().startswith("consumer ")
            for document in documents
        ):
            outbound_kinds.append("rpc-endpoint")
        if any(
            document.kind == "message-endpoint"
            and document.title.lower().startswith("producer ")
            for document in documents
        ):
            outbound_kinds.append("message-endpoint")
        if not outbound_kinds:
            return sections

        for section in sections:
            if section.get("id") != "integration":
                continue
            for page in section.get("pages", []):
                if set(page.get("document_kinds", [])) & set(outbound_kinds):
                    return sections

        output = [
            {**section, "pages": list(section.get("pages", []))}
            for section in sections
        ]
        page_count = sum(len(section["pages"]) for section in output)
        if page_count >= page_limit:
            for section in reversed(output):
                if section.get("id") == "overview" or not section["pages"]:
                    continue
                section["pages"].pop()
                if not section["pages"]:
                    output.remove(section)
                break
        integration = next(
            (section for section in output if section.get("id") == "integration"),
            None,
        )
        if integration is None:
            integration = {"id": "integration", "title": "外部系统集成", "pages": []}
            output.append(integration)
        integration["pages"].append({
            "id": "outbound-integrations",
            "title": "外部调用与协议集成",
            "objective": (
                "依据远程调用、RPC consumer 与消息 producer 事实说明本仓库主动调用的"
                "外部服务、协议、接口与证据；同时区分 provider 或 consumer 等入站端点。"
            ),
            "document_kinds": outbound_kinds,
        })
        return output

    def _normalize_wiki_sections(
        self, value: Any, available: set[str], page_limit: int,
    ) -> list[dict[str, Any]]:
        allowed_sections = {"overview", "architecture", "features", "data", "integration"}
        sections: list[dict[str, Any]] = []
        seen_pages: set[str] = set()
        if not isinstance(value, list):
            return []
        for section in value:
            if not isinstance(section, dict) or section.get("id") not in allowed_sections:
                continue
            pages = []
            for page in section.get("pages", []):
                if not isinstance(page, dict):
                    continue
                page_id = re.sub(r"[^a-z0-9-]+", "-", str(page.get("id", "")).lower()).strip("-")
                title = str(page.get("title", "")).strip()
                objective = str(page.get("objective", "")).strip()
                kinds = [
                    kind for kind in page.get("document_kinds", [])
                    if isinstance(kind, str) and kind in available
                ]
                if not page_id or page_id in seen_pages or not title or not objective or not kinds:
                    continue
                seen_pages.add(page_id)
                pages.append({
                    "id": page_id, "title": title[:80], "objective": objective[:300],
                    "document_kinds": list(dict.fromkeys(kinds))[:4],
                })
                if len(seen_pages) >= page_limit:
                    break
            if pages:
                sections.append({
                    "id": section["id"],
                    "title": str(section.get("title") or section["id"])[:40],
                    "pages": pages,
                })
            if len(seen_pages) >= page_limit:
                break
        return sections if any(section["id"] == "overview" for section in sections) else []

    def _validate_wiki_sections(
        self, sections: list[dict[str, Any]],
        documents: list[KnowledgeDocument], page_limit: int,
    ) -> list[dict[str, Any]]:
        """Keep only evidence-backed, materially distinct page plans."""
        output: list[dict[str, Any]] = []
        signatures: list[tuple[set[str], set[str]]] = []
        kept = 0
        for section in sections:
            pages = []
            for page in section.get("pages", []):
                candidate = {
                    **page, "section_id": section["id"],
                    "section_title": section["title"],
                }
                sources = self._retrieve_wiki_sources(candidate, documents)
                source_keys = {item.stable_key for item in sources}
                kinds = set(page["document_kinds"])
                if not sources or not self._document_evidence(sources):
                    continue
                duplicate = False
                for previous_kinds, previous_keys in signatures:
                    union = source_keys | previous_keys
                    overlap = len(source_keys & previous_keys) / len(union) if union else 1.0
                    if kinds == previous_kinds and overlap >= 0.85:
                        duplicate = True
                        break
                if duplicate:
                    continue
                pages.append(page)
                signatures.append((kinds, source_keys))
                kept += 1
                if kept >= page_limit:
                    break
            if pages:
                output.append({**section, "pages": pages})
            if kept >= page_limit:
                break
        return output

    def _wiki_complexity(
        self, profile: dict[str, Any], documents: list[KnowledgeDocument],
    ) -> dict[str, int]:
        """Calculate a language-neutral 4..hard-limit page budget."""
        counts = Counter(document.kind for document in documents)
        topic_groups = (
            ("repository-summary", "module-summary", "analysis-coverage"),
            ("module-summary", "component", "page-route"),
            ("relation",),
            ("http-endpoint", "page-route", "rpc-endpoint", "message-endpoint"),
            ("sql", "message-endpoint"),
            ("remote-call", "rpc-endpoint", "message-endpoint"),
        )
        topic_breadth = sum(
            any(counts.get(kind, 0) for kind in group) for group in topic_groups
        )
        module_count = counts.get("module-summary", 0) or len(
            profile.get("modules") or []
        )
        entrypoint_count = sum(counts.get(kind, 0) for kind in (
            "http-endpoint", "page-route", "rpc-endpoint", "message-endpoint",
        ))
        relation_count = sum(counts.get(kind, 0) for kind in (
            "relation", "remote-call",
        ))
        data_fact_count = counts.get("sql", 0) + counts.get("message-endpoint", 0)
        fact_count = sum(
            count for kind, count in counts.items()
            if kind not in {"repository-summary", "module-summary", "wiki-plan", "wiki-page"}
        )

        breadth_increment = 0 if topic_breadth <= 3 else 1 if topic_breadth == 4 else 2
        depth_increment = 0 if module_count < 4 else 1 if module_count < 10 else 2
        interaction_count = entrypoint_count + relation_count
        interaction_increment = (
            0 if interaction_count < 50 else 1 if interaction_count < 200 else 2
        )
        volume_increment = 0 if fact_count < 100 else 1 if fact_count < 500 else 2
        page_budget = min(
            self.wiki_page_limit,
            max(
                self.wiki_page_minimum,
                4 + breadth_increment + depth_increment
                + interaction_increment + volume_increment,
            ),
        )
        return {
            "page_budget": page_budget,
            "topic_breadth": topic_breadth,
            "module_count": module_count,
            "entrypoint_count": entrypoint_count,
            "relation_count": relation_count,
            "data_fact_count": data_fact_count,
            "fact_count": fact_count,
        }

    @staticmethod
    def _fallback_wiki_sections(available: set[str]) -> list[dict[str, Any]]:
        definitions = [
            ("overview", "项目概述", "project-overview", "项目简介与知识范围",
             "解释仓库的模块构成、技术边界和当前静态分析能够确认的整体能力。",
             ["repository-summary", "module-summary", "analysis-coverage"]),
            ("architecture", "系统架构", "architecture-boundaries", "架构设计与组件边界",
             "说明模块分层、组件类型、职责边界以及有证据支持的依赖结构。",
             ["module-summary", "component", "page-route"]),
            ("architecture", "系统架构", "component-interactions", "组件交互与调用关系",
             "说明组件之间已经被静态解析确认的调用、注入与依赖关系。",
             ["relation", "component"]),
            ("features", "核心功能", "service-capabilities", "核心功能与服务入口",
             "根据 HTTP、RPC 和消息端点说明系统对外提供的可核验能力。",
             ["http-endpoint", "page-route", "rpc-endpoint", "message-endpoint"]),
            ("data", "数据流与存储", "data-flow", "数据流与持久化",
             "根据 SQL、消息端点和调用关系说明可以确认的数据读写与流转路径。",
             ["sql", "message-endpoint", "relation"]),
            ("integration", "外部系统集成", "external-integrations", "外部服务与协议集成",
             "说明远程 HTTP、RPC 与消息协议形成的系统边界。",
             ["remote-call", "rpc-endpoint", "message-endpoint"]),
        ]
        grouped: dict[str, dict[str, Any]] = {}
        for section_id, section_title, page_id, title, objective, kinds in definitions:
            selected = [kind for kind in kinds if kind in available]
            if not selected:
                continue
            section = grouped.setdefault(section_id, {
                "id": section_id, "title": section_title, "pages": [],
            })
            section["pages"].append({
                "id": page_id, "title": title, "objective": objective,
                "document_kinds": selected,
            })
        return list(grouped.values())

    @staticmethod
    def _wiki_pages(plan: dict[str, Any]) -> list[dict[str, Any]]:
        pages = []
        for section in plan.get("sections", []):
            for page in section.get("pages", []):
                pages.append({
                    **page, "section_id": section["id"],
                    "section_title": section["title"],
                })
        return pages

    def _retrieve_wiki_sources(
        self, page: dict[str, Any], documents: list[KnowledgeDocument],
    ) -> list[KnowledgeDocument]:
        kinds = page["document_kinds"]
        terms = set(re.findall(
            r"[A-Za-z][A-Za-z0-9_.-]{2,}|[\u4e00-\u9fff]{2,}",
            f"{page['title']} {page['objective']}".lower(),
        ))
        buckets: list[list[KnowledgeDocument]] = []
        for kind in kinds:
            candidates = [document for document in documents if document.kind == kind]
            candidates.sort(key=lambda item: (
                -sum(term in f"{item.title} {item.content}".lower() for term in terms),
                item.stable_key,
            ))
            buckets.append(candidates)
        selected: list[KnowledgeDocument] = []
        while len(selected) < 30 and any(buckets):
            next_buckets = []
            for bucket in buckets:
                if bucket and len(selected) < 30:
                    selected.append(bucket.pop(0))
                if bucket:
                    next_buckets.append(bucket)
            buckets = next_buckets
        return selected

    @staticmethod
    def _document_evidence(
        documents: list[KnowledgeDocument],
    ) -> list[dict[str, Any]]:
        seen: set[tuple[Any, Any, Any]] = set()
        evidence: list[dict[str, Any]] = []
        for document in documents:
            for item in document.evidence:
                key = (item.get("path"), item.get("line_start"), item.get("line_end"))
                if key in seen or not key[0]:
                    continue
                seen.add(key)
                evidence.append(item)
        return evidence[:120]

    def _wiki_page_prompt(
        self, repository_name: str, branch: str, commit: str,
        page: dict[str, Any], documents: list[KnowledgeDocument],
    ) -> str:
        facts = [entry for _, entry in self._wiki_prompt_facts(documents)]
        format_contract = self._wiki_page_format_contract(page["section_id"])
        return (
            f"仓库：{repository_name}\n分支：{branch}\nCommit：{commit}\n"
            f"Wiki 章节：{page['section_title']}\n页面标题：{page['title']}\n"
            f"页面目标：{page['objective']}\n\n"
            "请写一篇漂亮、连贯、可直接阅读的中文工程 Wiki 页面。要求：\n"
            "1. 不要输出一级标题；严格按下方同类页面格式契约的二级标题及顺序组织内容。"
            "证据不足的章节仍保留标题并明确写“当前证据不足”，不要另造标题替代。\n"
            "2. 只能使用下列编号事实；禁止根据名称猜测业务语义。证据不足时明确说明。\n"
            "3. 关键结论末尾引用事实编号，如 `[F3]`；涉及源码时同时写 `来源：path:line-line`。\n"
            "4. 至少使用一个 Markdown 表格总结组件、接口或数据对象；内容少时可用事实覆盖表。\n"
            "5. 当至少存在两个有向关系时，加入一个 ```mermaid 代码块，只能使用 flowchart TD 或 sequenceDiagram；"
            "节点和箭头只能来自事实。flowchart 节点 ID 只能使用英文字母、数字和下划线，显示文字必须写成 "
            "A[\"文字\"]，子图必须写成 subgraph group_id[\"文字\"]，边文字写成 -->|\"文字\"|；"
            "严禁单引号标签、以引号直接命名 subgraph、`${}` 作为节点 ID、未加引号的路径、省略号占位和推测链路。"
            "sequenceDiagram 必须先声明 participant 并使用 A->>B: 文字。事实不足则不生成图。\n"
            "6. 不逐条机械复述事实，要解释事实之间能够确认的结构关系；结尾给出“证据边界”。\n"
            "7. 不要使用‘根据提供的信息’等对话措辞，不要编写部署、业务效果或性能结论。\n\n"
            "8. RPC direction=consumer 和消息 direction=producer 表示本仓库主动发出的调用；"
            "RPC provider 和消息 consumer 表示本仓库接收的入口，必须准确区分。\n"
            "9. 标为未分析的语言不得写成确认有 0 个组件、接口或调用；前端页面路由不是后端 HTTP 接口。\n"
            "10. 正文控制在 2400 个中文字符以内，优先保证结论完整，禁止在句子或表格中途结束。\n\n"
            "同类页面格式契约：\n" + format_contract + "\n\n"
            "确定性事实：\n" + "\n".join(facts)
        )

    def _wiki_prompt_facts(
        self, documents: list[KnowledgeDocument],
    ) -> list[tuple[KnowledgeDocument, str]]:
        included: list[tuple[KnowledgeDocument, str]] = []
        used = 0
        for index, document in enumerate(documents, start=1):
            evidence = ", ".join(
                f"{item.get('path')}:{item.get('line_start') or '?'}"
                + (f"-{item.get('line_end')}" if item.get("line_end") else "")
                for item in document.evidence[:8]
            ) or "无行级证据"
            entry = (
                f"[F{index}] 类型={document.kind}\n标题={document.title}\n"
                f"事实={document.content}\n源码证据={evidence}\n"
            )
            if included and used + len(entry) > self.wiki_input_chars:
                break
            included.append((document, entry))
            used += len(entry)
        return included

    def _wiki_page_references(
        self, content: str, documents: list[KnowledgeDocument],
    ) -> list[dict[str, Any]]:
        numbered = self._wiki_prompt_facts(documents)
        referenced = sorted({int(value) for value in re.findall(r"\[F([1-9]\d*)\]", content)})
        references: list[dict[str, Any]] = []
        for number in referenced:
            if number > len(numbered):
                references.append({
                    "number": number, "kind": "unresolved", "stable_key": "",
                    "title": "无法核对的引用", "content": "模型引用了未提供的事实编号。",
                    "evidence": [],
                })
                continue
            document = numbered[number - 1][0]
            references.append({
                "number": number, "kind": document.kind,
                "stable_key": document.stable_key, "title": document.title,
                "content": document.content, "evidence": document.evidence[:8],
            })
        return references

    @staticmethod
    def _wiki_page_format_contract(section_id: str) -> str:
        contracts = {
            "overview": (
                "依次输出：## 页面概览；## 仓库组成（表格列：模块或边界 | 可确认职责 | 关键证据）；"
                "## 关键流程；## 工程结论；## 证据边界。"
            ),
            "architecture": (
                "依次输出：## 架构范围；## 组件与职责（表格列：组件 | 类型 | 可确认职责 | 源码证据）；"
                "## 组件交互；## 架构图；## 工程结论；## 证据边界。"
            ),
            "features": (
                "依次输出：## 能力概览；## 主要入口（表格列：入口 | 协议或方法 | 能力 | 源码证据）；"
                "## 功能协作；## 工程结论；## 证据边界。"
            ),
            "data": (
                "依次输出：## 数据范围；## 数据操作（表格列：数据对象 | 操作 | 调用位置 | 源码证据）；"
                "## 数据流向；## 工程结论；## 证据边界。"
            ),
            "integration": (
                "依次输出：## 集成概览；## 出站调用清单（表格列：调用方 | 协议与方向 | 目标服务或接口 | 操作 | 源码证据）；"
                "## 调用关系流程；## 异常与证据边界；## 工程结论。必须分别说明 HTTP/Feign、Dubbo/RPC 和消息调用；"
                "没有某类证据时明确写无可确认记录，禁止省略或混淆 consumer/provider、producer/consumer 方向。"
            ),
        }
        return contracts.get(section_id, contracts["overview"])

    def _module_digest(self, module: str,
                       facts: dict[str, Any]) -> dict[str, Any]:
        groups = (
            "components", "endpoints", "remote_calls", "rpc_endpoints",
            "message_endpoints", "relations", "sql_statements", "page_routes",
        )

        def top_counts(values: list[str], limit: int = 20) -> dict[str, int]:
            return dict(Counter(value for value in values if value).most_common(limit))

        candidates = {
            "components": [
                f"{item.get('kind', '?')}:{item.get('qualified_name', '?')}"
                for item in facts.get("components", [])
            ],
            "endpoints": [
                f"{','.join(item.get('http_methods') or ['ANY'])} {item.get('path', '?')} "
                f"-> {item.get('controller', '?')}.{item.get('handler', '?')}"
                for item in facts.get("endpoints", [])
            ],
            "remote_calls": [
                f"{','.join(item.get('http_methods') or ['ANY'])} {item.get('path', '?')} "
                f"-> {item.get('target_service', '?')}"
                for item in facts.get("remote_calls", [])
            ],
            "rpc_endpoints": [
                f"{item.get('direction', '?')} {item.get('protocol', '?')} "
                f"{item.get('interface', '?')} group={item.get('group', '')} "
                f"version={item.get('version', '')}"
                for item in facts.get("rpc_endpoints", [])
            ],
            "message_endpoints": [
                f"{item.get('direction', '?')} {item.get('broker', '?')} "
                f"{item.get('destination', '?')}"
                for item in facts.get("message_endpoints", [])
            ],
            "relations": [
                f"{item.get('source', '?')} {item.get('kind', '?')} {item.get('target', '?')}"
                for item in facts.get("relations", [])
            ],
            "sql_statements": [
                f"{item.get('command', '?')} {item.get('namespace', '?')}."
                f"{item.get('statement_id', '?')} tables={','.join(item.get('tables') or [])}"
                for item in facts.get("sql_statements", [])
            ],
            "page_routes": [
                f"{item.get('framework', '?')} {item.get('path', '?')} -> {item.get('component', '?')}"
                for item in facts.get("page_routes", [])
            ],
        }
        digest: dict[str, Any] = {
            "strategy": "bounded-structural-digest-v1",
            "module": module,
            "analysis_coverage": facts.get("analysis_coverage", {}),
            "complete_fact_counts": {
                group: len(facts.get(group, [])) for group in groups
            },
            "distributions": {
                "component_kinds": top_counts([
                    item.get("kind", "") for item in facts.get("components", [])
                ]),
                "http_methods": top_counts([
                    method for item in facts.get("endpoints", [])
                    for method in item.get("http_methods", [])
                ]),
                "remote_protocols": top_counts([
                    item.get("protocol", "") for item in facts.get("remote_calls", [])
                ]),
                "rpc_protocols": top_counts([
                    item.get("protocol", "") for item in facts.get("rpc_endpoints", [])
                ]),
                "message_brokers": top_counts([
                    item.get("broker", "") for item in facts.get("message_endpoints", [])
                ]),
                "relation_kinds": top_counts([
                    item.get("kind", "") for item in facts.get("relations", [])
                ]),
                "sql_commands": top_counts([
                    item.get("command", "") for item in facts.get("sql_statements", [])
                ]),
                "sql_tables": top_counts([
                    table for item in facts.get("sql_statements", [])
                    for table in item.get("tables", [])
                ]),
            },
            "representative_examples": {group: [] for group in groups},
            "omitted_example_counts": {},
            "detail_location": "完整逐项事实保存在组件、接口、关系和 SQL 知识文档中",
        }
        budget = max(1000, self.summary_input_chars - 900)
        indexes = {group: 0 for group in groups}
        while True:
            added = False
            for group in groups:
                index = indexes[group]
                if index >= len(candidates[group]):
                    continue
                digest["representative_examples"][group].append(candidates[group][index])
                if len(json.dumps(digest, ensure_ascii=False)) > budget:
                    digest["representative_examples"][group].pop()
                    indexes[group] = len(candidates[group])
                    continue
                indexes[group] += 1
                added = True
            if not added:
                break
        digest["omitted_example_counts"] = {
            group: len(candidates[group]) - len(digest["representative_examples"][group])
            for group in groups
        }
        return digest

    def _repository_digest(
        self, module_summaries: list[dict[str, str]],
    ) -> dict[str, Any]:
        digest: dict[str, Any] = {
            "strategy": "bounded-repository-index-v1",
            "complete_module_count": len(module_summaries),
            "modules": [],
            "omitted_module_count": 0,
            "detail_location": "完整内容保存在各模块摘要知识文档中",
        }
        budget = max(1000, self.summary_input_chars - 900)
        for item in module_summaries:
            summary = item.get("summary", "")
            entry = {
                "module": item.get("module", "."),
                "summary_excerpt": summary[:800],
                "omitted_chars": max(0, len(summary) - 800),
            }
            digest["modules"].append(entry)
            if len(json.dumps(digest, ensure_ascii=False)) > budget:
                digest["modules"].pop()
                break
        digest["omitted_module_count"] = len(module_summaries) - len(digest["modules"])
        return digest

    @staticmethod
    def _fingerprint(value: Any) -> str:
        encoded = json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    @staticmethod
    def _without_evidence(value: Any) -> Any:
        if isinstance(value, dict):
            return {
                key: KnowledgeBuilder._without_evidence(item)
                for key, item in value.items() if key != "evidence"
            }
        if isinstance(value, list):
            return [KnowledgeBuilder._without_evidence(item) for item in value]
        return value

    def _cached_summary(self, stable_key: str, source_hash: str,
                        evidence: list[dict[str, Any]]) -> KnowledgeDocument | None:
        cached = self.cache.get(stable_key)
        if cached is None or not cached.source_hash or cached.source_hash != source_hash:
            return None
        return replace(
            cached, evidence=evidence, embedding=list(cached.embedding)
        )

    @staticmethod
    def _deduplicate(documents: list[KnowledgeDocument]) -> list[KnowledgeDocument]:
        """Collapse repeated analyzer relations while preserving all source evidence."""
        unique: dict[str, KnowledgeDocument] = {}
        for document in documents:
            existing = unique.get(document.stable_key)
            if existing is None:
                unique[document.stable_key] = document
                continue
            seen = {
                (item.get("path"), item.get("line_start"), item.get("line_end"))
                for item in existing.evidence
            }
            existing.evidence.extend(item for item in document.evidence if (
                item.get("path"), item.get("line_start"), item.get("line_end")
            ) not in seen)
        return list(unique.values())

    async def _embed(self, documents: list[KnowledgeDocument]) -> None:
        pending: list[KnowledgeDocument] = []
        for document in documents:
            cached = self.cache.get(document.stable_key)
            if (cached is not None and cached.embedding_hash and
                    cached.embedding_hash == document.embedding_hash and
                    len(cached.embedding) == self.client.dimensions):
                document.embedding = list(cached.embedding)
                self.stats["reused_embeddings"] += 1
            elif (document.embedding and
                  len(document.embedding) == self.client.dimensions):
                self.stats["reused_embeddings"] += 1
            else:
                document.embedding = []
                pending.append(document)
        for start in range(0, len(pending), self.batch_size):
            batch = pending[start:start + self.batch_size]
            vectors = await self.client.embed([
                f"{document.title}\n{document.content}" for document in batch
            ], phase="document-embedding")
            for document, vector in zip(batch, vectors, strict=True):
                document.embedding = vector
            self.stats["embedding_requests"] += 1
            self.stats["generated_embeddings"] += len(batch)

    @staticmethod
    def _analysis(profile: dict[str, Any]) -> dict[str, Any]:
        value = profile.get("code_analysis") or profile.get("java_analysis")
        return value if isinstance(value, dict) else {}

    def _fact_documents(self, profile: dict[str, Any]) -> list[KnowledgeDocument]:
        analysis = self._analysis(profile)
        documents: list[KnowledgeDocument] = []
        for language, coverage in sorted(profile.get("analysis_coverage", {}).items()):
            if coverage.get("status") == "not_analyzed":
                documents.append(KnowledgeDocument(
                    "analysis-coverage", f"analysis-coverage:{language}",
                    f"{language}：未分析",
                    f"检测到 {coverage.get('files', 0)} 个 {language} 文件；该语言未分析，"
                    "组件、接口、调用和数据访问数量未知，不能写成确认有 0 个。",
                    [],
                ))
        for component in analysis.get("components", []):
            documents.append(KnowledgeDocument(
                "component", f"component:{component['qualified_name']}",
                f"{component['kind']} {component['qualified_name']}",
                f"类型={component['kind']} 模块={component['module']}",
                [component["evidence"]],
            ))
        for route in analysis.get("page_routes", []):
            documents.append(KnowledgeDocument(
                "page-route", f"page-route:{route['framework']}:{route['path']}:{route['component']}",
                f"{route['path']} → {route['component']}",
                f"前端框架={route['framework']} 页面组件={route['component']}",
                [route["evidence"]],
            ))
        for endpoint in analysis.get("endpoints", []):
            methods = ",".join(endpoint["http_methods"])
            documents.append(KnowledgeDocument(
                "http-endpoint",
                f"endpoint:{endpoint['controller']}:{endpoint['handler']}:{methods}:{endpoint['path']}",
                f"{methods} {endpoint['path']}",
                f"控制器={endpoint['controller']} 处理方法={endpoint['handler']}",
                [endpoint["evidence"]],
            ))
        for call in analysis.get("remote_calls", []):
            methods = ",".join(call["http_methods"])
            documents.append(KnowledgeDocument(
                "remote-call",
                f"remote:{call['caller']}:{methods}:{call['path']}:{call['target_service']}",
                f"{methods} {call['path']} -> {call['target_service']}",
                f"调用方={call['caller']} 协议={call['protocol']} 目标服务={call['target_service']}",
                [call["evidence"]],
            ))
        for endpoint in analysis.get("rpc_endpoints", []):
            documents.append(KnowledgeDocument(
                "rpc-endpoint",
                f"rpc:{endpoint['direction']}:{endpoint['interface']}:{endpoint['group']}:{endpoint['version']}:{endpoint['symbol']}",
                f"{endpoint['direction']} {endpoint['protocol']} {endpoint['interface']}",
                f"方向={endpoint['direction']} 协议={endpoint['protocol']} "
                f"符号={endpoint['symbol']} group={endpoint['group'] or '默认'} "
                f"version={endpoint['version'] or '默认'}",
                [endpoint["evidence"]],
            ))
        for endpoint in analysis.get("message_endpoints", []):
            documents.append(KnowledgeDocument(
                "message-endpoint",
                f"message:{endpoint['broker']}:{endpoint['direction']}:{endpoint['destination']}:{endpoint['handler']}",
                f"{endpoint['direction']} {endpoint['broker']} {endpoint['destination']}",
                f"方向={endpoint['direction']} broker={endpoint['broker']} "
                f"处理符号={endpoint['handler']}", [endpoint["evidence"]],
            ))
        for statement in analysis.get("sql_statements", []):
            documents.append(KnowledgeDocument(
                "sql", f"sql:{statement['namespace']}:{statement['statement_id']}",
                f"{statement['command']} {statement['namespace']}.{statement['statement_id']}",
                f"SQL={statement['sql']} 数据表={','.join(statement['tables']) or '未知'}",
                [statement["evidence"]],
            ))
        for relation in analysis.get("relations", []):
            documents.append(KnowledgeDocument(
                "relation", f"relation:{relation['source']}:{relation['kind']}:{relation['target']}",
                f"{relation['source']} {relation['kind']} {relation['target']}",
                f"来源={relation['source']} 关系={relation['kind']} 目标={relation['target']}",
                [relation["evidence"]],
            ))
        return documents

    def _module_facts(self, module: str, profile: dict[str, Any]) -> dict[str, Any]:
        analysis = self._analysis(profile)

        def belongs(item: dict[str, Any]) -> bool:
            path = (item.get("evidence") or {}).get("path", "")
            return module == "." or path == module or path.startswith(module + "/")

        return {
            "module": module,
            "analysis_coverage": profile.get("analysis_coverage", {}),
            "components": [item for item in analysis.get("components", []) if item.get("module") == module],
            "page_routes": [item for item in analysis.get("page_routes", []) if belongs(item)],
            "endpoints": [item for item in analysis.get("endpoints", []) if belongs(item)],
            "remote_calls": [item for item in analysis.get("remote_calls", []) if belongs(item)],
            "rpc_endpoints": [item for item in analysis.get("rpc_endpoints", []) if belongs(item)],
            "message_endpoints": [item for item in analysis.get("message_endpoints", []) if belongs(item)],
            "relations": [item for item in analysis.get("relations", []) if belongs(item)],
            "sql_statements": [item for item in analysis.get("sql_statements", []) if belongs(item)],
        }

    @staticmethod
    def _evidence_from_facts(facts: dict[str, Any]) -> list[dict[str, Any]]:
        seen: set[tuple[str, int | None, int | None]] = set()
        output: list[dict[str, Any]] = []
        for group in (
            "components", "endpoints", "remote_calls", "rpc_endpoints",
            "message_endpoints", "relations", "sql_statements", "page_routes",
        ):
            for item in facts.get(group, []):
                evidence = item.get("evidence")
                if not isinstance(evidence, dict) or not evidence.get("path"):
                    continue
                key = (evidence["path"], evidence.get("line_start"), evidence.get("line_end"))
                if key not in seen:
                    seen.add(key)
                    output.append(evidence)
        return output
