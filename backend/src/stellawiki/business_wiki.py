"""Business-first Wiki navigation and pages grounded in numbered source records."""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections import defaultdict
from typing import Any

from stellawiki.business_facts import BusinessFact
from stellawiki.knowledge import KnowledgeDocument
from stellawiki.model_client import SummaryTruncatedError


WIKI_FORMAT_VERSION = "business-wiki-v2"
PAGE_HEADINGS = {
    "overview": ("代码库定位", "核心能力", "业务模块", "模块关系", "外部依赖"),
    "module": ("模块介绍", "功能列表", "核心业务对象", "业务规则", "模块关联关系"),
    "function": ("功能介绍", "触发条件", "输入信息", "业务逻辑", "业务规则",
                 "状态流转", "异常处理", "输出结果", "关联功能", "实现依据"),
}
REQUIRED_HEADINGS = {
    "overview": {"代码库定位"},
    "module": {"模块介绍"},
    "function": {"功能介绍", "实现依据"},
}
SOURCE_KINDS = {
    "http-endpoint", "page-route", "rpc-endpoint", "message-endpoint",
    "remote-call", "sql", "relation", "component", "business-process",
}


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]


def _inventory(facts: list[BusinessFact], documents: list[KnowledgeDocument]) -> list[dict]:
    """Keep individual source records; summaries are not proof of a feature."""
    records = []
    for fact in facts:
        records.append({
            "key": fact.stable_key, "kind": fact.fact_type,
            "text": " ".join(fact.content[:300].split()),
            "evidence": [{"path": fact.path, "line_start": fact.line_start,
                          "line_end": fact.line_end}],
        })
    for document in documents:
        if document.kind in SOURCE_KINDS and document.evidence:
            records.append({
                "key": document.stable_key, "kind": document.kind,
                "text": " ".join(f"{document.title}：{document.content}"[:300].split()),
                "evidence": document.evidence[:3],
            })
    # References in a process document are local to that document. Never
    # interpret them as citations against the new page's inventory.
    for record in records:
        record["text"] = re.sub(r"\[F([1-9]\d*)\]", r"（原文编号 \1）", record["text"])
    # Round robin by kind prevents a large API list from hiding rules and flows.
    buckets: dict[str, list[dict]] = defaultdict(list)
    for record in sorted(records, key=lambda item: item["key"]):
        buckets[record["kind"]].append(record)
    selected = []
    while buckets and len(selected) < 100:
        for kind in sorted(list(buckets)):
            selected.append(buckets[kind].pop(0))
            if not buckets[kind]:
                del buckets[kind]
            if len(selected) >= 100:
                break
    for number, record in enumerate(selected, 1):
        record["number"] = number
    return selected


def _parse_plan(raw: str, records: list[dict]) -> list[dict]:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip())
    value = json.loads(cleaned[cleaned.index("{"):cleaned.rindex("}") + 1])
    if not isinstance(value, dict) or not isinstance(value.get("modules"), list):
        raise ValueError("business wiki plan must contain modules")
    result = []
    seen_modules: set[str] = set()

    def references(value: Any) -> list[int]:
        if not isinstance(value, list):
            return []
        return list(dict.fromkeys(number for number in value
                                  if type(number) is int and 1 <= number <= len(records)))[:16]

    for module in value["modules"][:12]:
        if not isinstance(module, dict):
            continue
        title = str(module.get("title", "")).strip()[:60]
        evidence = references(module.get("evidence"))
        if (not title or title in {"真实业务模块名", "业务模块", "模块"}
                or not evidence or title in seen_modules
                or not isinstance(module.get("functions"), list)):
            continue
        seen_modules.add(title)
        functions = []
        seen_features: set[str] = set()
        remaining = max(0, 40 - sum(len(item["functions"]) for item in result))
        for feature in module["functions"][:remaining]:
            if not isinstance(feature, dict):
                continue
            feature_title = str(feature.get("title", "")).strip()[:80]
            feature_evidence = references(feature.get("evidence"))
            if (feature_title and feature_title not in {"具体业务功能名", "业务功能", "功能"}
                    and feature_evidence and feature_title not in seen_features):
                seen_features.add(feature_title)
                functions.append({"title": feature_title, "evidence": feature_evidence})
        result.append({"title": title, "evidence": evidence, "functions": functions})
    if not result:
        raise ValueError("no source-backed business modules")
    return result


def _source_lines(records: list[dict], numbers: list[int]) -> str:
    return "\n".join(
        f"[F{number}] {records[number - 1]['kind']}：{records[number - 1]['text']} "
        f"({records[number - 1]['evidence'][0]['path']}:"
        f"{records[number - 1]['evidence'][0].get('line_start') or '?'})"
        for number in numbers
    )


def _page_prompt(repository: str, page_type: str, title: str,
                 records: list[dict], numbers: list[int],
                 related_items: list[dict]) -> str:
    headings = "；".join(PAGE_HEADINGS[page_type])
    required = "、".join(f"## {h}" for h in PAGE_HEADINGS[page_type]
                         if h in REQUIRED_HEADINGS[page_type])
    return (
        f"为 {repository} 的《{title}》撰写面向开发人员的业务 Wiki。"
        f"页面类型={page_type}。允许的栏目及顺序：{headings}。\n"
        "栏目标题必须与上述文字逐字一致，使用 ## 二级标题并保持顺序；"
        + ("必须包含 ## 业务模块，每个模块一条带来源的列表项。" if related_items and page_type == "overview"
           else "必须包含 ## 功能列表，每项功能一条带来源的列表项。" if related_items else "")
        + f"本页必填标题为 {required}，第一行直接输出第一个必填标题。\n"
        "其余栏目只在有事实支持时输出；每段或每条步骤末尾标注真实的 [F编号]。"
        "功能页的业务逻辑按有证据的处理顺序写编号步骤；无法证明顺序时说明已知动作，不编造顺序。"
        "使用简短段落、列表和编号步骤解释业务；不要机械罗列类名、方法名或接口。"
        "不要使用表格、代码块或三级标题。每个列表项必须单独引用，禁止合写或使用脚注。"
        f"例如段落末尾使用 [F{numbers[0]}]，每次必须选择与内容对应的实际编号。"
        "不得把代码目录当成业务模块，不得把源码未覆盖写成 0 个。"
        "不得编造产品文档、历史迭代、状态迁移、异常分支、业务效果或模块调用方向。"
        "没有产品文档依据时，实现依据只引用下面的源码证据。"
        "如果证据仅能证明技术入口，不足以确认业务含义，直接说明边界。"
        "不要输出一级标题、空栏目或泛泛的占位话术。正文控制在 2200 个中文字符以内，"
        "句子必须完整。\n"
        f"已识别的模块或功能：{json.dumps(related_items, ensure_ascii=False)}\n"
        f"源码事实：\n{_source_lines(records, numbers)}"
    )


def _page_references(content: str, records: list[dict], numbers: list[int],
                     page_type: str, has_related_items: bool = False) -> list[dict]:
    lines = [line.strip() for line in content.splitlines()]
    if any(line.startswith(("```", "# ", "### ")) for line in lines):
        raise ValueError("wiki page contains unsupported layout")
    headings = [line[3:].strip() for line in lines if line.startswith("## ")]
    allowed = PAGE_HEADINGS[page_type]
    required = set(REQUIRED_HEADINGS[page_type])
    if has_related_items and page_type in {"overview", "module"}:
        required.add("业务模块" if page_type == "overview" else "功能列表")
    if (not headings or not required <= set(headings)
            or len(headings) != len(set(headings))
            or any(heading not in allowed for heading in headings)
            or headings != sorted(headings, key=allowed.index)):
        raise ValueError("wiki page headings do not match the business template")
    sections: dict[str, list[str]] = {}
    active: str | None = None
    for line in lines:
        if line.startswith("## "):
            active = line[3:].strip()
            sections[active] = []
        elif line and active:
            sections[active].append(line)
        elif line and active is None:
            raise ValueError("wiki page has text before its first section")
    if any(not lines for lines in sections.values()):
        raise ValueError("wiki page has an empty section")
    if "业务逻辑" in sections:
        steps = sections["业务逻辑"]
        step_numbers = [int(match.group(1)) for line in steps
                        if (match := re.match(r"^(\d+)\.\s+", line))]
        if len(step_numbers) != len(steps) or step_numbers != list(range(1, len(steps) + 1)):
            raise ValueError("business logic must contain ordered numbered steps")
    paragraphs: list[list[str]] = []
    current: list[str] = []
    for index, line in enumerate(lines):
        if not line or line.startswith("## "):
            if current:
                paragraphs.append(current)
                current = []
            continue
        if line.startswith("|"):
            if current:
                paragraphs.append(current)
                current = []
            if re.fullmatch(r"[|:\-\s]+", line) or (
                index + 1 < len(lines) and re.fullmatch(r"[|:\-\s]+", lines[index + 1])
            ):
                continue
            paragraphs.append([line])
            continue
        if re.match(r"^(?:\d+\.\s|[-*]\s)", line) and current:
            paragraphs.append(current)
            current = []
        current.append(line)
    if current:
        paragraphs.append(current)
    if any(not re.search(r"\[F[1-9]\d*\]", " ".join(paragraph))
           for paragraph in paragraphs):
        raise ValueError("wiki page contains an uncited statement")
    cited = sorted({int(number) for number in re.findall(r"\[F([1-9]\d*)\]", content)})
    if not cited or not set(cited) <= set(numbers):
        raise ValueError("wiki page has missing or unknown source references")
    return [{
        "number": number, "kind": records[number - 1]["kind"],
        "stable_key": records[number - 1]["key"],
        "title": records[number - 1]["text"][:100],
        "content": records[number - 1]["text"],
        "evidence": records[number - 1]["evidence"],
    } for number in cited]


def _fallback(page_type: str, title: str, records: list[dict], numbers: list[int],
              related_items: list[dict]) -> str:
    heading = PAGE_HEADINGS[page_type][0]
    lines = [f"## {heading}", ""]
    for number in numbers[:12]:
        record = records[number - 1]
        lines.append(f"- {record['text']} [F{number}]")
    if related_items and page_type in {"overview", "module"}:
        lines.extend(["", "## 业务模块" if page_type == "overview" else "## 功能列表", ""])
        for item in related_items:
            lines.append(f"- {item['title']} [F{item['evidence'][0]}]")
    if page_type == "function":
        lines.extend(["", "## 实现依据", ""])
        for number in numbers[:12]:
            source = records[number - 1]["evidence"][0]
            lines.append(f"- 源码：{source['path']}:{source.get('line_start') or '?'} [F{number}]")
    return "\n".join(lines)


def _canonical_implementation_basis(content: str, records: list[dict],
                                    numbers: list[int]) -> str:
    """Always show real code locations, never model-invented document links."""
    prefix = content.split("## 实现依据", 1)[0].rstrip()
    cited = sorted({int(value) for value in re.findall(r"\[F([1-9]\d*)\]", prefix)})
    cited = [number for number in cited if number in numbers] or numbers[:1]
    lines = [prefix, "", "## 实现依据", ""]
    for number in cited[:16]:
        record = records[number - 1]
        source = record["evidence"][0]
        lines.append(
            f"- 代码位置：{source['path']}:{source.get('line_start') or '?'}；"
            f"源码记录：{record['text'][:140]} [F{number}]"
        )
    return "\n".join(lines)


async def build_business_wiki(repository: str, facts: list[BusinessFact],
                              source_documents: list[KnowledgeDocument], client,
                              *, stats: dict | None = None,
                              use_model: bool = True,
                              cache: dict[str, KnowledgeDocument] | None = None) -> list[KnowledgeDocument]:
    """Build a dynamic business outline. Failure of one page never stops others."""
    records = _inventory(facts, source_documents)
    if not records:
        return []
    stats = stats if stats is not None else {}
    stats.update(business_wiki_plan_status="complete", business_wiki_page_failures=[])
    plan_input = [{"number": item["number"], "kind": item["kind"],
                   "text": item["text"], "source": item["evidence"][0]}
                  for item in records]
    prompt = (
        "请根据源码事实为代码仓库规划业务 Wiki。只返回 JSON："
        '{"modules":[{"title":"真实业务模块名","evidence":[1,2],'
        '"functions":[{"title":"具体业务功能名","evidence":[2,3]}]}]}。'
        "模块和功能数量依照证据动态确定；不能按代码目录、类名或接口路径机械分组。"
        "每个模块、功能必须给出支撑其业务含义的编号；无充分证据时少建，"
        "不要根据行业惯例补出功能。功能应是用户能理解的业务动作，不是技术方法。"
        "至少使用源码明确表达的业务规则、流程或接口所能证实的功能。\n"
        + json.dumps(plan_input, ensure_ascii=False)
    )
    cache = cache or {}
    plan_hash = _digest(WIKI_FORMAT_VERSION + repository + prompt)
    previous = cache.get("wiki-plan")
    modules = []
    if previous and previous.source_hash == plan_hash:
        modules = _parse_plan(previous.content, records)
        stats["reused_business_plan"] = True
    if not modules and use_model:
        try:
            raw = await client.summarize(prompt, phase="wiki-plan",
                                         max_tokens=int(os.getenv("WIKI_PLAN_MAX_TOKENS", "4800")))
            modules = _parse_plan(raw, records)
        except ValueError:
            try:
                repaired = await client.summarize(
                    prompt + "\n上次输出未通过 JSON 或来源编号校验。请仅返回有效 JSON；"
                    "每个模块和功能都要有来自上述事实的 evidence 编号。",
                    phase="wiki-plan",
                    max_tokens=int(os.getenv("WIKI_PLAN_MAX_TOKENS", "4800")),
                )
                modules = _parse_plan(repaired, records)
                stats["business_wiki_plan_repaired"] = True
            except (RuntimeError, ValueError) as exc:
                stats["business_wiki_plan_status"] = type(exc).__name__
        except RuntimeError as exc:
            stats["business_wiki_plan_status"] = type(exc).__name__
    elif not modules:
        stats["business_wiki_plan_status"] = "ChatUnavailable"
    page_limit = int(os.getenv("BUSINESS_WIKI_PAGE_LIMIT", "24"))
    if page_limit < 1:
        raise ValueError("business wiki page limit must be positive")
    planned_modules = modules
    original_modules = len(planned_modules)
    module_slots = min(12, max(1, (page_limit - 1) // 2)) if page_limit > 1 else 0
    modules = [{**module, "functions": []} for module in
               planned_modules[:module_slots]]
    function_budget = page_limit - 1 - len(modules)
    while function_budget:
        added = 0
        for module, original in zip(modules, planned_modules):
            if len(module["functions"]) < len(original["functions"]):
                module["functions"].append(original["functions"][len(module["functions"])])
                function_budget -= 1
                added += 1
            if not function_budget:
                break
        if not added:
            break
    stats["business_wiki_modules_planned"] = original_modules
    stats["business_wiki_modules_published"] = len(modules)
    stats["business_wiki_functions_published"] = sum(len(item["functions"]) for item in modules)
    sections: list[dict] = [{
        "id": "overview", "title": "总览",
        "pages": [{"id": "project-overview", "title": "总览",
                   "objective": "代码库定位、核心能力和已识别业务模块"}],
    }]
    pages = [("overview", "project-overview", "总览", "overview",
              list(range(1, min(len(records), 24) + 1)), [])]
    for module in modules:
        section_id = f"module-{_digest(module['title'])}"
        sections.append({"id": section_id, "title": module["title"], "pages": []})
        page_id = "introduction"
        sections[-1]["pages"].append({
            "id": page_id, "title": "模块介绍", "objective": f"{module['title']}的功能、对象和规则",
        })
        module_numbers = list(dict.fromkeys(
            [feature["evidence"][0] for feature in module["functions"]]
            + module["evidence"] + [number for feature in module["functions"]
                                    for number in feature["evidence"][:2]]
        ))[:32]
        pages.append((section_id, page_id, f"{module['title']} · 模块介绍", "module", module_numbers,
                      module["functions"]))
        for feature in module["functions"]:
            page_id = f"function-{_digest(module['title'] + ':' + feature['title'])}"
            sections[-1]["pages"].append({
                "id": page_id, "title": feature["title"],
                "objective": f"{feature['title']}的触发、处理、规则和结果",
            })
            pages.append((section_id, page_id, feature["title"], "function",
                          list(dict.fromkeys(module["evidence"][:4] + feature["evidence"])), []))
    overview_numbers = list(dict.fromkeys(
        [number for module in modules for number in module["evidence"][:2]]
        + list(range(1, min(len(records), 24) + 1))
    ))[:32]
    pages[0] = (*pages[0][:4], overview_numbers, modules)
    navigation = {"version": 3, "format": WIKI_FORMAT_VERSION, "sections": sections,
                  "modules": planned_modules}
    stats["wiki_page_sources"] = {}
    output = [KnowledgeDocument(
        "wiki-plan", "wiki-plan", "业务 Wiki 目录",
        json.dumps(navigation, ensure_ascii=False),
        source_hash=plan_hash if planned_modules else plan_hash + ":fallback",
    )]
    for section_id, page_id, title, page_type, numbers, related_items in pages:
        stable_key = f"wiki:{section_id}:{page_id}"
        page_prompt = _page_prompt(repository, page_type, title, records, numbers, related_items)
        page_hash = _digest(WIKI_FORMAT_VERSION + stable_key + page_prompt)
        previous = cache.get(stable_key)
        if previous and previous.source_hash == page_hash:
            output.append(previous)
            stats["wiki_page_sources"][stable_key] = "reused"
            continue
        if previous and previous.source_hash == page_hash + ":fallback":
            page_prompt += (
                "\n本页上次回退，本次请用简洁格式。只使用上面列出的栏目，保留必填栏目。"
                "每个栏目下直接写一到三个短句，每行末尾都要有本页实际提供的 [F编号]。"
                "不写前言、结语、分隔线、表格、嵌套列表或独立的来源清单。"
                "如有业务逻辑栏目，每行用 1. 之类的连续数字加英文点和空格开头。"
                "实现依据栏目只写带编号的依据，不写文件路径。"
            )
        stats["wiki_page_sources"][stable_key] = "model"
        try:
            if not use_model:
                raise RuntimeError("chat unavailable")
            try:
                content = await client.summarize(
                    page_prompt, phase="wiki-page",
                    max_tokens=int(os.getenv("WIKI_PAGE_MAX_TOKENS", "4800")),
                )
            except SummaryTruncatedError:
                essential = [item["evidence"][0] for item in related_items]
                numbers = list(dict.fromkeys(
                    essential + numbers[:max(1, len(numbers) // 2)]
                ))[:32]
                stats.setdefault("business_wiki_short_retries", []).append(stable_key)
                content = await client.summarize(
                    _page_prompt(repository, page_type, title, records, numbers,
                                 related_items)
                    + "\n本次重试请只保留最关键的完整结论，正文不超过 1200 个中文字符。",
                    phase="wiki-page",
                    max_tokens=int(os.getenv("WIKI_PAGE_MAX_TOKENS", "4800")),
                )
            references = _page_references(content, records, numbers, page_type,
                                          bool(related_items))
            if page_type == "function":
                content = _canonical_implementation_basis(content, records, numbers)
                references = _page_references(content, records, numbers, page_type)
        except (RuntimeError, ValueError) as exc:
            stats["business_wiki_page_failures"].append({
                "stable_key": stable_key, "reason": type(exc).__name__,
            })
            content = _fallback(page_type, title, records, numbers, related_items)
            page_hash += ":fallback"
            stats["wiki_page_sources"][stable_key] = "fallback"
            references = _page_references(content, records, numbers, page_type,
                                          bool(related_items))
        evidence = [item for reference in references for item in reference["evidence"]][:120]
        output.append(KnowledgeDocument(
            "wiki-page", stable_key, title, content, evidence=evidence,
            references=references,
            source_hash=page_hash,
        ))
    for document in output:
        document.embedding_hash = hashlib.sha256(
            f"{document.title}\n{document.content}".encode("utf-8")
        ).hexdigest()
    return output
