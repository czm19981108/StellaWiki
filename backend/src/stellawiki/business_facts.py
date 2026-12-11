"""Conservative, read-only extraction of source-backed business candidates."""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path

from stellawiki.analyzers.profiler import IGNORED_DIRECTORIES


BUSINESS_FACT_VERSION = "business-v3"


BUSINESS_WORDS = re.compile(
    r"业务|客户(?!端)|账户|交易|订单|支付|金额|状态|规则|校验|产品|合同|审批|清算|结算|"
    r"\b(?:business|customer|account|transaction|order|payment|amount|status|rule|validation)\b",
    re.I,
)
BUSINESS_HEADINGS = re.compile(
    r"业务|客户(?!端)|账户|交易|订单|支付|金额|合同|审批|清算|结算|术语|领域|场景|"
    r"\b(?:business|customer|account|transaction|order|payment|glossary|domain)\b",
    re.I,
)
BUSINESS_IDENTIFIER = re.compile(
    r"业务|客户(?!端)|账户|交易|订单|支付|金额|合同|"
    r"Order|Payment|Account|Customer|Transaction|Amount|Status|Rule"
)
SENSITIVE = re.compile(
    r"password|passwd|secret|private.?key|access.?key|api.?key|token|credential|"
    r"authorization|bearer\s+\S+|AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9_]{20,}|"
    r"BEGIN (?:RSA |OPENSSH )?PRIVATE KEY",
    re.I,
)
VALIDATION = re.compile(
    r"@(NotNull|NotBlank|NotEmpty|Size|Min|Max|DecimalMin|DecimalMax|Pattern|Email|Positive|Negative)\b"
)
FIELD = re.compile(
    r"^\s*(?:private|protected|public)\s+(?!static\b)(?:[\w<>?,.\[\] ]+)\s+\w+\s*(?:;|=)"
)
ASSERTION = re.compile(r"\b(?:assert\w+|verify)\s*\(")
CONSTANT = re.compile(r"^\s*(?:(?:public|private|protected)\s+)?static\s+final\s+.+?\s+[A-Z][A-Z_0-9]*\s*=.+;")
ENUM_VALUE = re.compile(r"^\s*([A-Z][A-Z_0-9]*)\s*(?:\([^;]*\))?\s*[,;]")
PROCESS_HEADING = re.compile(r"业务流程|处理流程|审批流程|交易流程|状态流转|\b(?:business|approval|order|payment)\s+(?:process|flow|workflow)\b", re.I)
PROCESS_STEP = re.compile(r"^(?:步骤\s*)?(?P<number>\d{1,2})[.)、：:]\s*(?P<label>\S.{2,})$")
PROCESS_ARROW = re.compile(
    r"(?:状态|status)\s*[:：]?\s*(?P<source>[\w\u4e00-\u9fff-]{1,30})\s*"
    r"(?:->|→|=>)\s*(?P<target>[\w\u4e00-\u9fff-]{1,30})(?=$|[\s，。；;,.])", re.I,
)
PROCESS_FROM = re.compile(
    r"状态\s*从\s*(?P<source>[\w\u4e00-\u9fff-]{1,30})\s*(?:状态)?\s*"
    r"(?:变更|转换|流转|迁移)为\s*(?P<target>[\w\u4e00-\u9fff-]{1,30})(?=$|[\s，。；;,.])"
)
DOC_NAMES = {"readme.md", "readme.txt"}
DOC_SUFFIXES = {".md", ".markdown", ".rst"}


@dataclass(frozen=True)
class BusinessFact:
    stable_key: str
    fact_type: str
    source_type: str
    module: str
    content: str
    path: str
    line_start: int
    line_end: int
    process_group: str = ""


def explicit_transition(content: str) -> tuple[str, str] | None:
    match = PROCESS_ARROW.search(content) or PROCESS_FROM.search(content)
    if match is None or match.group("source") == match.group("target"):
        return None
    return match.group("source"), match.group("target")


def _module(path: str, modules: list[str]) -> str:
    matches = [name for name in modules if name != "." and
               (path == name or path.startswith(name.rstrip("/") + "/"))]
    return max(matches, key=len) if matches else "."


def extract_business_facts(root: Path, modules: list[str],
                           stats: dict | None = None) -> list[BusinessFact]:
    """Return literal source excerpts only; never infer a business conclusion."""
    facts: dict[str, BusinessFact] = {}
    counts = {"scanned_files": 0, "eligible_files": 0, "oversize_files": 0,
              "sensitive_excerpts": 0, "duplicate_excerpts": 0}

    def add(fact_type: str, source_type: str, path: str, line: int,
            content: str, line_end: int | None = None,
            process_group: str = "") -> None:
        content = content.strip()
        if not content or len(content) > 500:
            return
        if SENSITIVE.search(content):
            counts["sensitive_excerpts"] += 1
            return
        identity = f"{path}\0{fact_type}\0{content}"
        if process_group:
            identity += f"\0{process_group}"
        digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
        key = f"business:{digest}"
        if key in facts:
            counts["duplicate_excerpts"] += 1
        facts.setdefault(key, BusinessFact(
            key, fact_type, source_type, _module(path, modules),
            content, path, line, line_end or line, process_group,
        ))

    for current, directories, filenames in os.walk(root):
        directories[:] = sorted(name for name in directories
                                if name not in IGNORED_DIRECTORIES and not name.startswith("."))
        for filename in sorted(filenames):
            path = Path(current, filename)
            counts["scanned_files"] += 1
            relative = path.relative_to(root).as_posix()
            lower = filename.lower()
            if SENSITIVE.search(relative):
                continue
            is_doc = lower in DOC_NAMES or path.suffix.lower() in DOC_SUFFIXES
            suffix = path.suffix.lower()
            is_java = suffix == ".java"
            is_source = suffix in {".java", ".py", ".ts", ".tsx", ".js", ".jsx"}
            if not (is_doc or is_source) or path.is_symlink():
                continue
            try:
                if path.stat().st_size > 256_000:
                    counts["oversize_files"] += 1
                    continue
                lines = path.read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeError):
                continue
            counts["eligible_files"] += 1
            if is_doc:
                in_business_section = False
                in_process_section = False
                in_fence = False
                section_counts: dict[str, int] = {}
                process_group = ""
                for number, raw in enumerate(lines, 1):
                    line = raw.strip()
                    if line.startswith("```"):
                        in_fence = not in_fence
                        continue
                    if in_fence:
                        continue
                    if line.startswith("#"):
                        in_process_section = bool(PROCESS_HEADING.search(line))
                        in_business_section = bool(BUSINESS_HEADINGS.search(line)) or in_process_section
                        process_group = ""
                        if in_process_section:
                            heading = line.lstrip("# ").strip()
                            section_counts[heading] = section_counts.get(heading, 0) + 1
                            process_group = f"{relative}::{heading}#{section_counts[heading]}"
                        continue
                    if not (
                        in_business_section or
                        (lower in DOC_NAMES and BUSINESS_WORDS.search(line))
                    ):
                        continue
                    if explicit_transition(line):
                        add("process-transition", "project-document", relative,
                            number, line, process_group=process_group or relative)
                    step = PROCESS_STEP.match(line) if in_process_section else None
                    if step and 1 <= int(step.group("number")) <= 20:
                        add("process-step", "project-document", relative,
                            number, line, process_group=process_group)
                    excerpt = re.sub(r"^[-*\d.\s]+", "", line)
                    if len(excerpt) >= 6:
                        add("document-statement", "project-document", relative, number, excerpt)
                continue

            is_test = (
                "/test/" in f"/{relative.lower()}/" or "/tests/" in f"/{relative.lower()}/" or
                lower.startswith("test_") or lower.endswith(("test.java", "_test.py", ".test.ts", ".test.js"))
            )
            is_model = is_java and (bool(re.search(r"(?:DTO|VO|Entity|DO)\.java$", filename, re.I)) or any(
                re.search(r"@(Entity|TableName|Table)\b", line) for line in lines
            ))
            pending_validation: tuple[str, int] | None = None
            enum_name = ""
            enum_depth = 0
            test_name = ""
            test_indent = 0
            for number, raw in enumerate(lines, 1):
                line = raw.strip()
                if not line:
                    continue
                if is_test:
                    if test_name and (line.startswith("}") or (
                        suffix == ".py" and
                        len(raw) - len(raw.lstrip()) <= test_indent
                    )):
                        test_name = ""
                    named_test = re.search(r"\b(?:void|def|function)\s+(test\w+)\s*\(", line, re.I)
                    if named_test:
                        test_name = named_test.group(1)
                        test_indent = len(raw) - len(raw.lstrip())
                enum_match = re.search(r"\benum\s+(\w+)", line) if is_java else None
                if enum_match:
                    enum_name = enum_match.group(1)
                    enum_depth = 0
                is_assertion = ASSERTION.search(line) or (
                    suffix == ".py" and line.startswith("assert ")
                ) or (suffix in {".ts", ".tsx", ".js", ".jsx"} and "expect(" in line)
                if is_test and is_assertion and BUSINESS_HEADINGS.search(line):
                    add("test-assertion", "test", relative, number, line)
                if line.startswith(("//", "/*", "*", "#")) and BUSINESS_WORDS.search(line):
                    excerpt = re.sub(r"^(?://|/\*+|\*+|#)\s?", "", line).removesuffix("*/").strip()
                    if len(excerpt) >= 8:
                        add("explicit-comment", "code-comment", relative, number, excerpt)
                if line.startswith(("//", "/*", "*", "#")):
                    excerpt = re.sub(r"^(?://|/\*+|\*+|#)\s?", "", line).removesuffix("*/").strip()
                    group = f"{relative}::{test_name}" if is_test and test_name else relative
                    if explicit_transition(excerpt):
                        add("process-transition", "test" if is_test else "code-comment",
                            relative, number, excerpt, process_group=group)
                    step = PROCESS_STEP.match(excerpt) if is_test and test_name else None
                    if step and 1 <= int(step.group("number")) <= 20:
                        add("process-step", "test", relative, number, excerpt,
                            process_group=group)
                if not is_java:
                    continue
                if VALIDATION.search(line):
                    pending_validation = (line, number)
                    if FIELD.search(line):
                        add("validation", "code-constraint", relative, number, line)
                        pending_validation = None
                    continue
                if pending_validation and FIELD.search(line):
                    annotation, annotation_line = pending_validation
                    add("validation", "code-constraint", relative, annotation_line,
                        f"{annotation} {line}", number)
                    pending_validation = None
                elif not line.startswith("@"):
                    pending_validation = None
                if is_model and FIELD.search(line):
                    add("model-field", "code-declaration", relative, number, line)
                if CONSTANT.search(line) and BUSINESS_WORDS.search(line.replace("_", " ")):
                    add("constant", "code-declaration", relative, number, line)
                if enum_name and ENUM_VALUE.match(line) and (
                    BUSINESS_IDENTIFIER.search(enum_name) or BUSINESS_WORDS.search(line)
                ):
                    add("enum-value", "code-declaration", relative, number, line)
                if enum_name:
                    enum_depth += raw.count("{") - raw.count("}")
                    if enum_depth <= 0 and "}" in raw:
                        enum_name = ""
    result = sorted(facts.values(), key=lambda fact: (fact.path, fact.line_start, fact.fact_type))
    if stats is not None:
        by_type: dict[str, int] = {}
        for fact in result:
            by_type[fact.fact_type] = by_type.get(fact.fact_type, 0) + 1
        stats.update(counts, extracted_facts=len(result), facts_by_type=by_type)
    return result
