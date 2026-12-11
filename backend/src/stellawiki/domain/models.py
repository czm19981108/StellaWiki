from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any


class Language(StrEnum):
    JAVA = "java"
    PYTHON = "python"
    TYPESCRIPT = "typescript"
    JAVASCRIPT = "javascript"
    VUE = "vue"
    OTHER = "other"


class BuildSystem(StrEnum):
    MAVEN = "maven"
    GRADLE = "gradle"
    PYTHON = "python"
    NPM = "npm"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class SourceStatistics:
    files: int = 0
    bytes: int = 0


@dataclass(frozen=True)
class Evidence:
    path: str
    line_start: int | None = None
    line_end: int | None = None


@dataclass(frozen=True)
class JavaComponent:
    qualified_name: str
    name: str
    kind: str
    module: str
    evidence: Evidence


@dataclass(frozen=True)
class HttpEndpoint:
    http_methods: list[str]
    path: str
    controller: str
    handler: str
    evidence: Evidence


@dataclass(frozen=True)
class ServiceIdentity:
    name: str
    source: str
    evidence: Evidence


@dataclass(frozen=True)
class RemoteCall:
    protocol: str
    target_service: str
    http_methods: list[str]
    path: str
    caller: str
    evidence: Evidence


@dataclass(frozen=True)
class MessageEndpoint:
    broker: str
    direction: str
    destination: str
    handler: str
    evidence: Evidence


@dataclass(frozen=True)
class RpcEndpoint:
    protocol: str
    direction: str
    interface: str
    group: str
    version: str
    symbol: str
    evidence: Evidence


@dataclass(frozen=True)
class CodeRelation:
    source: str
    target: str
    kind: str
    evidence: Evidence


@dataclass(frozen=True)
class SqlStatement:
    namespace: str
    statement_id: str
    command: str
    sql: str
    tables: list[str]
    evidence: Evidence


@dataclass(frozen=True)
class PageRoute:
    path: str
    component: str
    framework: str
    evidence: Evidence


@dataclass
class JavaAnalysis:
    components: list[JavaComponent] = field(default_factory=list)
    endpoints: list[HttpEndpoint] = field(default_factory=list)
    service_identities: list[ServiceIdentity] = field(default_factory=list)
    remote_calls: list[RemoteCall] = field(default_factory=list)
    message_endpoints: list[MessageEndpoint] = field(default_factory=list)
    rpc_endpoints: list[RpcEndpoint] = field(default_factory=list)
    relations: list[CodeRelation] = field(default_factory=list)
    sql_statements: list[SqlStatement] = field(default_factory=list)
    page_routes: list[PageRoute] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class ProjectProfile:
    root: str
    languages: dict[str, SourceStatistics] = field(default_factory=dict)
    build_systems: list[BuildSystem] = field(default_factory=list)
    frameworks: list[str] = field(default_factory=list)
    modules: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    java_analysis: JavaAnalysis | None = None
    code_analysis: JavaAnalysis | None = None
    analysis_coverage: dict[str, dict[str, Any]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
