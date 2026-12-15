"""Evidence-linked business pages built from the conservative fact inventory."""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import replace

from stellawiki.business_facts import BusinessFact
from stellawiki.knowledge import KnowledgeDocument


BUSINESS_KNOWLEDGE_VERSION = "business-pages-v6"

SECTIONS = (
    ("business-overview", "业务概述", {"document-statement", "explicit-comment", "test-assertion"}),
    ("business-terms", "业务术语", {"enum-value", "constant", "document-statement"}),
    ("business-rules", "显式规则与约束", {"validation", "test-assertion", "constant", "enum-value"}),
    ("business-dictionary", "领域模型与数据字典", {"model-field", "enum-value"}),
)


def _reference(number: int, fact: BusinessFact, evidence: list[dict] | None = None) -> dict:
    return {
        "number": number, "kind": "business-fact", "stable_key": fact.stable_key,
        "title": f"{fact.fact_type} · {fact.path}:{fact.line_start}",
        "content": fact.content,
        "evidence": evidence or [{"path": fact.path, "line_start": fact.line_start,
                                   "line_end": fact.line_end}],
    }


def _selected(facts: list[BusinessFact], kinds: set[str], limit: int = 32) -> list[BusinessFact]:
    """Cover modules before filling remaining capacity; keep prompts bounded."""
    candidates = sorted((fact for fact in facts if fact.fact_type in kinds),
                        key=lambda fact: (fact.path, fact.stable_key))
    by_module: dict[str, list[BusinessFact]] = {}
    for fact in candidates:
        by_module.setdefault(fact.module, []).append(fact)
    picked: list[BusinessFact] = []
    while by_module and len(picked) < limit:
        for module in sorted(list(by_module)):
            picked.append(by_module[module].pop(0))
            if not by_module[module]:
                del by_module[module]
            if len(picked) >= limit:
                break
    return picked


def _batches(facts: list[BusinessFact], kinds: set[str], kind: str,
             title: str) -> list[tuple[str, str, list[BusinessFact]]]:
    """Keep the landing page concise and cover remaining evidence by module."""
    first = _selected(facts, kinds)
    if not first:
        return []
    pages = [(kind, title, first)]
    used = {fact.stable_key for fact in first}
    by_module: dict[str, list[BusinessFact]] = {}
    for fact in sorted(facts, key=lambda item: (item.module, item.path, item.stable_key)):
        if fact.fact_type not in kinds or fact.stable_key in used:
            continue
        by_module.setdefault(fact.module, []).append(fact)
    for module, module_facts in sorted(by_module.items()):
        module_key = hashlib.sha256(module.encode()).hexdigest()[:10]
        for start in range(0, len(module_facts), 32):
            number = start // 32 + 1
            pages.append((f"{kind}:detail:{module_key}:{number}",
                          f"{title} · {module} · {number}", module_facts[start:start + 32]))
    return pages


def _extractive(title: str, selected: list[BusinessFact], total: int) -> str:
    lines = [f"本页按源码原文整理了 {len(selected)} 条候选事实（本类共 {total} 条）。"
             "这些内容尚未经过业务口径确认；仅能确认源码中存在下列声明。"]
    for number, fact in enumerate(selected, 1):
        lines.append(f"- **{fact.module}**：{fact.content} [F{number}]")
    if total > len(selected):
        lines.append("其他候选事实可在本类详情页或“业务候选事实”中继续查看。")
    return "\n\n".join([f"## {title}", "\n".join(lines)])


def _format_failures(generated: str, selected_count: int) -> list[str]:
    lines = [line.strip() for line in generated.splitlines() if line.strip()]
    bullets = [line for line in lines if line.startswith("- ")]
    failures = []
    if not bullets:
        failures.append("no-bullets")
    if any(not line.startswith(("- ", "## ")) for line in lines):
        failures.append("invalid-line-format")
    if any(not re.search(r"\[F([1-9]\d*)\]$", line) for line in bullets):
        failures.append("missing-fact-reference")
    if any(not 1 <= int(index) <= selected_count
           for line in bullets for index in re.findall(r"\[F([1-9]\d*)\]", line)):
        failures.append("unknown-fact-reference")
    return failures


async def build_business_documents(facts: list[BusinessFact], client, *,
                                   use_model: bool = True,
                                   cache: dict[str, KnowledgeDocument] | None = None,
                                   stats: dict | None = None) -> tuple[list[KnowledgeDocument], bool]:
    """Return pages and whether all model calls were verified; never invent citations."""
    output: list[KnowledgeDocument] = []
    max_tokens = int(os.getenv("BUSINESS_PAGE_MAX_TOKENS", "1600"))
    model_detail_limit = int(os.getenv("BUSINESS_MODEL_DETAIL_PAGE_LIMIT", "4"))
    if max_tokens < 1:
        raise ValueError("business page max tokens must be positive")
    if model_detail_limit < 0:
        raise ValueError("business model detail page limit cannot be negative")
    degraded = False
    cache = cache or {}
    if stats is not None:
        stats.update(reused_business_pages=0, generated_business_pages=0,
                     business_validation_failures={}, business_page_failures={},
                     business_coverage={})
    for kind, title, kinds in SECTIONS:
        representatives: dict[tuple[str, str, str], BusinessFact] = {}
        evidence_by_key: dict[str, list[dict]] = {}
        source_keys_by_key: dict[str, list[str]] = {}
        for fact in facts:
            if fact.fact_type not in kinds:
                continue
            signature = (fact.module, fact.fact_type, fact.content.strip())
            representative = representatives.setdefault(signature, fact)
            source_keys_by_key.setdefault(representative.stable_key, []).append(fact.stable_key)
            evidence_by_key.setdefault(representative.stable_key, []).append({
                "path": fact.path, "line_start": fact.line_start,
                "line_end": fact.line_end,
            })
        batches = _batches(list(representatives.values()), kinds, kind, title)
        if not batches:
            continue
        total = sum(fact.fact_type in kinds for fact in facts)
        cited_keys: set[str] = set()
        model_input_keys: set[str] = set()
        source_only_pages = 0
        included_keys = {fact.stable_key for _, _, selected in batches for fact in selected}
        for page_index, (stable_key, page_title, selected) in enumerate(batches):
            model_enabled = use_model and page_index <= model_detail_limit
            references = [_reference(index, fact, evidence_by_key[fact.stable_key])
                          for index, fact in enumerate(selected, 1)]
            content = _extractive(page_title, selected, total)
            source_hash = hashlib.sha256(json.dumps({
                "version": BUSINESS_KNOWLEDGE_VERSION, "kind": kind,
                "page": stable_key,
                "total": total if stable_key == kind else None,
                "facts": [(fact.stable_key, source_keys_by_key[fact.stable_key])
                          for fact in selected],
            }, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
            previous = cache.get(stable_key)
            if (model_enabled and previous is not None and previous.source_hash == source_hash
                    and previous.references):
                cited = {int(value) for value in re.findall(r"\[F([1-9]\d*)\]", previous.content)}
                if cited and max(cited) <= len(selected):
                    output.append(replace(
                        previous,
                        references=[references[number - 1] for number in sorted(cited)],
                        evidence=[item for number in sorted(cited)
                                  for item in references[number - 1]["evidence"]][:120],
                        embedding=list(previous.embedding),
                    ))
                    cited_keys.update(selected[number - 1].stable_key for number in cited)
                    if stats is not None:
                        stats["reused_business_pages"] += 1
                    continue
            prompt_facts = [
                {"number": index, "type": fact.fact_type, "module": fact.module,
                 "text": fact.content, "source": f"{fact.path}:{fact.line_start}"}
                for index, fact in enumerate(selected, 1)
            ]
            prompt = (
                f"将以下候选源码事实整理成简短的《{page_title}》。只允许逐条解释输入原文；"
                "按同一业务对象或术语归组；有证据的不同事实尽量覆盖，"
                "重复或纯技术片段可以略去，严禁为凑数量推测业务含义。"
                "每一条非标题内容必须以至少一个真实编号 [F数字] 结尾。"
                "无法确认业务含义时保留原文或说明未知。不要补写制度、流程或字段语义。"
                "仅输出 Markdown 二级标题和无序列表；不要输出代码块。"
                "标题行以 ## 加空格开头，其他每行均以减号加空格开头，句末标点放在来源编号之前。\n"
                + json.dumps(prompt_facts, ensure_ascii=False)
            )
            if model_enabled:
                try:
                    model_input_keys.update(fact.stable_key for fact in selected)
                    generated = (await client.summarize(
                        prompt, phase=kind, max_tokens=max_tokens
                    )).strip()
                    generated = re.sub(r"(?m)^[ \t]*[*+][ \t]+", "- ", generated)
                    failures = _format_failures(generated, len(selected))
                    if failures:
                        if stats is not None:
                            stats["business_validation_failures"][stable_key] = failures
                        raise ValueError("business summary format validation failed")
                    content = "\n".join(line.strip() for line in generated.splitlines()
                                        if line.strip())
                except Exception as exc:
                    degraded = True
                    source_only_pages += 1
                    source_hash = hashlib.sha256(f"{source_hash}:fallback".encode()).hexdigest()
                    if stats is not None:
                        stats["business_page_failures"][stable_key] = type(exc).__name__
            elif not use_model:
                degraded = True
                source_only_pages += 1
                source_hash = hashlib.sha256(f"{source_hash}:fallback".encode()).hexdigest()
            else:
                source_only_pages += 1
                source_hash = hashlib.sha256(f"{source_hash}:source-only".encode()).hexdigest()
            if stable_key == kind and len(batches) > 1:
                content = (f"本类共发现 {total} 条候选事实；本页是摘要，"
                           "其余内容请在左侧同类详情页继续查看。\n\n" + content)
            cited = {int(value) for value in re.findall(r"\[F([1-9]\d*)\]", content)}
            cited_keys.update(selected[number - 1].stable_key for number in cited)
            evidence = [item for number in sorted(cited)
                        for item in references[number - 1]["evidence"]][:120]
            output.append(KnowledgeDocument(
                kind=kind, stable_key=stable_key, title=page_title, content=content,
                evidence=evidence, references=[references[number - 1] for number in sorted(cited)],
                source_hash=source_hash,
                embedding_hash=hashlib.sha256(f"{page_title}\n{content}".encode()).hexdigest(),
            ))
            if stats is not None:
                stats["generated_business_pages"] += 1
        if stats is not None:
            stats["business_coverage"][kind] = {
                "eligible": total, "included": len(included_keys),
                "model_input": len(model_input_keys), "cited": len(cited_keys),
                "pages": len(batches), "source_only_pages": source_only_pages,
                "not_included": total - len(included_keys),
            }
    return output, degraded
