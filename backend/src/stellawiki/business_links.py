"""Conservative business/technical navigation and explicit source aliases."""

from __future__ import annotations

import re
from dataclasses import dataclass

from stellawiki.business_facts import BusinessFact
from stellawiki.knowledge import KnowledgeDocument


BUSINESS_LINK_VERSION = "business-links-v1"
BUSINESS_KINDS = {"business-overview", "business-terms", "business-rules",
                  "business-dictionary", "business-process"}


@dataclass(frozen=True)
class BusinessTechnicalLink:
    business_key: str
    technical_key: str
    relation_kind: str
    via_fact_key: str
    business_evidence: dict
    technical_evidence: dict


@dataclass(frozen=True)
class BusinessAlias:
    term: str
    alias: str
    fact_key: str
    path: str
    line_start: int


EXPLICIT_ALIAS = re.compile(
    r"(?P<term>[\w\u4e00-\u9fff]{2,40})[（(]"
    r"(?:简称|又称|别名)\s*[:：]?\s*"
    r"(?P<alias>[\w\u4e00-\u9fff]{2,30})[）)]"
)
ENUM_LABEL = re.compile(
    r'^\s*(?P<term>[A-Z][A-Z_0-9]{1,39})\s*\(\s*["\']'
    r'(?P<alias>[\u4e00-\u9fff][^"\']{0,29})["\']'
)


def extract_explicit_aliases(facts: list[BusinessFact]) -> list[BusinessAlias]:
    output: dict[tuple[str, str, str], BusinessAlias] = {}
    for fact in facts:
        match = EXPLICIT_ALIAS.search(fact.content)
        if match is None and fact.fact_type == "enum-value":
            match = ENUM_LABEL.search(fact.content)
        if match is None:
            continue
        term, alias = match.group("term"), match.group("alias")
        if term.casefold() == alias.casefold():
            continue
        key = (term.casefold(), alias.casefold(), fact.stable_key)
        output[key] = BusinessAlias(term, alias, fact.stable_key,
                                    fact.path, fact.line_start)
    return sorted(output.values(), key=lambda item: (item.term, item.alias, item.fact_key))


def _range_distance(fact: BusinessFact, evidence: dict) -> int | None:
    if evidence.get("path") != fact.path:
        return None
    start = evidence.get("line_start")
    if not isinstance(start, int) or start < 1:
        return None
    end = evidence.get("line_end")
    end = end if isinstance(end, int) and end >= start else start
    return max(start - fact.line_end, fact.line_start - end, 0)


def build_business_technical_links(
    facts: list[BusinessFact], documents: list[KnowledgeDocument],
) -> list[BusinessTechnicalLink]:
    """Link only same-file nearby evidence; relation means location, not causality."""
    technical_by_path: dict[str, list[tuple[KnowledgeDocument, dict]]] = {}
    for document in documents:
        if document.kind in BUSINESS_KINDS | {"wiki-page", "wiki-plan", "repository-summary", "module-summary"}:
            continue
        for evidence in document.evidence:
            if evidence.get("path"):
                technical_by_path.setdefault(evidence["path"], []).append((document, evidence))

    fact_links: dict[str, list[BusinessTechnicalLink]] = {}
    for fact in facts:
        matches: list[tuple[int, KnowledgeDocument, dict]] = []
        for document, technical_evidence in technical_by_path.get(fact.path, []):
            distance = _range_distance(fact, technical_evidence)
            if distance is not None and distance <= 30:
                matches.append((distance, document, technical_evidence))
        matches.sort(key=lambda item: (item[0], item[1].stable_key))
        seen: set[str] = set()
        for distance, document, technical_evidence in matches:
            if document.stable_key in seen:
                continue
            seen.add(document.stable_key)
            fact_links.setdefault(fact.stable_key, []).append(BusinessTechnicalLink(
                business_key=fact.stable_key, technical_key=document.stable_key,
                relation_kind="same-source-line" if distance == 0 else "same-file-nearby",
                via_fact_key=fact.stable_key,
                business_evidence={"path": fact.path, "line_start": fact.line_start,
                                   "line_end": fact.line_end},
                technical_evidence=technical_evidence,
            ))
            if len(seen) >= 4:
                break

    links = [link for items in fact_links.values() for link in items]
    for page in documents:
        if page.kind not in BUSINESS_KINDS:
            continue
        seen_technical: set[str] = set()
        for reference in page.references:
            for link in fact_links.get(reference.get("stable_key", ""), []):
                if link.technical_key in seen_technical:
                    continue
                seen_technical.add(link.technical_key)
                links.append(BusinessTechnicalLink(
                    business_key=page.stable_key, technical_key=link.technical_key,
                    relation_kind="cites-linked-fact", via_fact_key=link.via_fact_key,
                    business_evidence=link.business_evidence,
                    technical_evidence=link.technical_evidence,
                ))
                if len(seen_technical) >= 12:
                    break
            if len(seen_technical) >= 12:
                break
    return sorted(links, key=lambda item: (item.business_key, item.technical_key))
