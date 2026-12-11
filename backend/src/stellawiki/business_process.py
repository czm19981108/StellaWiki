"""Deterministic pilot diagrams from explicit transitions or ordered steps."""

from __future__ import annotations

import hashlib
import json
import re

from stellawiki.business_facts import BusinessFact, PROCESS_STEP, explicit_transition
from stellawiki.knowledge import KnowledgeDocument


BUSINESS_PROCESS_VERSION = "business-process-v1"


def _label(value: str) -> str:
    """Keep Mermaid labels inert; the exact source remains in the cited fact."""
    return re.sub(r"[^\w\u4e00-\u9fff -]", " ", value).strip()[:48] or "未知"


def _title(group: str) -> str:
    return group.rsplit("::", 1)[-1].rsplit("#", 1)[0] if "::" in group else group


def _document(group: str, mode: str, facts: list[BusinessFact]) -> KnowledgeDocument:
    references = []
    evidence = []
    lines = ["## 可确认的流程证据"]
    graph = ["flowchart TD"]
    nodes: dict[str, str] = {}

    def node(name: str) -> str:
        if name not in nodes:
            identifier = f"N{len(nodes) + 1}"
            nodes[name] = identifier
            graph.append(f'  {identifier}["{_label(name)}"]')
        return nodes[name]

    for number, fact in enumerate(facts, 1):
        references.append({
            "number": number, "kind": "business-fact", "stable_key": fact.stable_key,
            "title": f"{fact.fact_type} · {fact.path}:{fact.line_start}",
            "content": fact.content,
            "evidence": [{"path": fact.path, "line_start": fact.line_start,
                          "line_end": fact.line_end}],
        })
        evidence.append(references[-1]["evidence"][0])
        lines.append(f"- {fact.content} [F{number}]")
        if mode == "transition":
            source, target = explicit_transition(fact.content) or (None, None)
            if source and target:
                graph.append(f'  {node(source)} -->|"状态迁移 F{number}"| {node(target)}')
        elif number > 1:
            previous = facts[number - 2]
            graph.append(f'  {node(previous.content)} -->|"编号顺序 F{number - 1} F{number}"| {node(fact.content)}')
        else:
            node(fact.content)

    lines.extend([
        "", "## 流程图", "```mermaid", *graph, "```", "", "## 证据边界",
        "图中仅呈现源码明确写出的状态方向或编号顺序；外部服务内部步骤、运行时分支和未写出的条件均未知。",
    ])
    title = f"{_title(group)} · {'状态迁移' if mode == 'transition' else '编号步骤'}"
    content = "\n".join(lines)
    stable_key = f"business-process:{mode}:{hashlib.sha256(group.encode()).hexdigest()[:20]}"
    source_hash = hashlib.sha256(json.dumps({
        "version": BUSINESS_PROCESS_VERSION, "group": group, "mode": mode,
        "facts": [fact.stable_key for fact in facts],
    }, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    return KnowledgeDocument(
        kind="business-process", stable_key=stable_key, title=title,
        content=content, evidence=evidence, references=references,
        source_hash=source_hash,
        embedding_hash=hashlib.sha256(f"{title}\n{content}".encode()).hexdigest(),
    )


def build_business_process_documents(
    facts: list[BusinessFact], limit: int = 6,
) -> list[KnowledgeDocument]:
    """No page for a bare state list, one step, or a broken step sequence."""
    groups: dict[str, list[BusinessFact]] = {}
    for fact in facts:
        if fact.fact_type in {"process-transition", "process-step"} and fact.process_group:
            groups.setdefault(fact.process_group, []).append(fact)
    pages: list[KnowledgeDocument] = []
    for group in sorted(groups):
        group_facts = sorted(groups[group], key=lambda fact: (fact.path, fact.line_start))
        transitions = [fact for fact in group_facts
                       if fact.fact_type == "process-transition" and explicit_transition(fact.content)]
        if transitions:
            pages.append(_document(group, "transition", transitions[:12]))
        steps = [fact for fact in group_facts if fact.fact_type == "process-step"]
        numbers = [int(PROCESS_STEP.match(fact.content).group("number"))
                   for fact in steps if PROCESS_STEP.match(fact.content)]
        if len(steps) >= 2 and numbers == list(range(1, len(steps) + 1)):
            pages.append(_document(group, "steps", steps[:12]))
        if len(pages) >= limit:
            break
    return pages[:limit]
