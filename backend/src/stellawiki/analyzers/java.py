"""Deterministic M3 extraction for the Java trial repositories.

This parser intentionally covers common Spring/MyBatis source conventions. It does
not claim compiler-level type resolution; every emitted fact retains source evidence.
"""

from __future__ import annotations

import ast
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from stellawiki.domain.models import (
    CodeRelation, Evidence, HttpEndpoint, JavaAnalysis, JavaComponent,
    MessageEndpoint, RemoteCall, RpcEndpoint, ServiceIdentity, SqlStatement,
)


COMPONENT_ANNOTATIONS = {
    "RestController": "controller",
    "Controller": "controller",
    "Service": "service",
    "Mapper": "mapper",
    "Repository": "mapper",
    "FeignClient": "remote-client",
}
HTTP_ANNOTATIONS = {
    "GetMapping": ["GET"],
    "PostMapping": ["POST"],
    "PutMapping": ["PUT"],
    "DeleteMapping": ["DELETE"],
    "PatchMapping": ["PATCH"],
}
SQL_ANNOTATIONS = {"Select", "Insert", "Update", "Delete"}
DECLARATION = re.compile(
    r"\b(class|interface)\s+(\w+)(?:\s+extends\s+[\w.<>, ?]+)?(?:\s+implements\s+[\w.<>, ?]+)?"
)
METHOD = re.compile(
    r"(?:(?:public|protected|private|static|final|synchronized|abstract|default|native)\s+)*"
    r"[\w.$<>\[\], ?]+\s+(\w+)\s*\((.*)\)",
    re.DOTALL,
)
FIELD = re.compile(
    r"\b(?:private|protected|public)\s+(?:static\s+)?(?:final\s+)?"
    r"([A-Z]\w*)(?:<[^;=]+>)?\s+\w+\s*(?:[;=])"
)


@dataclass(frozen=True)
class _Reference:
    source: str
    target_name: str
    line: int
    path: str


class JavaAnalyzer:
    def analyze(self, root: Path, modules: list[str]) -> JavaAnalysis:
        result = JavaAnalysis()
        self._parse_service_identities(root, result)
        references: list[_Reference] = []
        for path in sorted(root.rglob("*.java")):
            if any(part in {".git", "target", "build"} for part in path.parts):
                continue
            try:
                self._parse_java(root, path, modules, result, references)
            except OSError as exc:
                result.warnings.append(f"unable to read {path.relative_to(root).as_posix()}: {exc}")
        self._resolve_relations(result, references)
        for path in sorted(root.rglob("*.xml")):
            if any(part in {".git", "target", "build"} for part in path.parts):
                continue
            self._parse_mapper_xml(root, path, result)
        result.components.sort(key=lambda item: (item.qualified_name, item.kind))
        result.endpoints.sort(key=lambda item: (item.path, item.http_methods, item.controller))
        result.service_identities.sort(key=lambda item: (item.name, item.evidence.path))
        result.remote_calls.sort(key=lambda item: (
            item.target_service, item.path, item.http_methods, item.caller,
        ))
        result.message_endpoints.sort(key=lambda item: (
            item.broker, item.destination, item.direction, item.handler,
        ))
        result.rpc_endpoints.sort(key=lambda item: (
            item.protocol, item.interface, item.direction, item.symbol,
        ))
        result.relations.sort(key=lambda item: (item.source, item.kind, item.target))
        result.sql_statements.sort(key=lambda item: (item.namespace, item.statement_id))
        return result

    @staticmethod
    def _module_for(relative_path: str, modules: list[str]) -> str:
        matches = [module for module in modules if relative_path == module or relative_path.startswith(module + "/")]
        return max(matches, key=len) if matches else "."

    @staticmethod
    def _annotation_name(annotation: str) -> str:
        match = re.match(r"@(?:[\w.]+\.)?(\w+)", annotation)
        return match.group(1) if match else ""

    @staticmethod
    def _annotation_paths(annotation: str) -> list[str]:
        values = re.findall(r'"([^"\r\n]+)"', annotation)
        return values or [""]

    @staticmethod
    def _join_path(base: str, child: str) -> str:
        parts = [part.strip("/") for part in (base, child) if part.strip("/")]
        return "/" + "/".join(parts) if parts else "/"

    def _parse_java(
        self, root: Path, path: Path, modules: list[str], result: JavaAnalysis,
        references: list[_Reference],
    ) -> None:
        source = path.read_text(encoding="utf-8", errors="replace")
        lines = source.splitlines()
        package_match = re.search(r"^\s*package\s+([\w.]+)\s*;", source, re.MULTILINE)
        package = package_match.group(1) if package_match else ""
        relative = path.relative_to(root).as_posix()
        pending: list[tuple[str, int]] = []
        annotation_buffer = ""
        annotation_line = 0
        annotation_depth = 0
        current_name = ""
        qualified_name = ""
        component_kind = ""
        controller_base = ""
        feign_target = ""
        feign_base = ""

        primary_declaration = DECLARATION.search(source)
        primary_name = primary_declaration.group(2) if primary_declaration else path.stem
        primary_qualified_name = f"{package}.{primary_name}" if package else primary_name
        self._parse_annotated_sql(
            lines, primary_qualified_name, relative, result
        )

        for number, raw_line in enumerate(lines, 1):
            stripped = raw_line.strip()
            if annotation_buffer:
                annotation_buffer += " " + stripped
                annotation_depth += stripped.count("(") - stripped.count(")")
                if annotation_depth <= 0:
                    pending.append((annotation_buffer, annotation_line))
                    annotation_buffer = ""
                continue
            if stripped.startswith("@"):
                annotation_buffer = stripped
                annotation_line = number
                annotation_depth = stripped.count("(") - stripped.count(")")
                if annotation_depth <= 0:
                    pending.append((annotation_buffer, annotation_line))
                    annotation_buffer = ""
                continue

            declaration = DECLARATION.search(stripped)
            if declaration:
                current_name = declaration.group(2)
                qualified_name = f"{package}.{current_name}" if package else current_name
                annotation_names = [self._annotation_name(value) for value, _ in pending]
                component_kind = next(
                    (kind for annotation, kind in COMPONENT_ANNOTATIONS.items() if annotation in annotation_names),
                    "",
                )
                request = next(
                    (value for value, _ in pending if self._annotation_name(value) == "RequestMapping"),
                    "",
                )
                controller_base = self._annotation_paths(request)[0] if request else ""
                feign = next(
                    (value for value, _ in pending if self._annotation_name(value) == "FeignClient"),
                    "",
                )
                feign_target = self._named_annotation_value(
                    feign, ("name", "value", "serviceId")
                ) if feign else ""
                feign_base = self._named_annotation_value(feign, ("path",)) if feign else ""
                if component_kind:
                    result.components.append(JavaComponent(
                        qualified_name=qualified_name,
                        name=current_name,
                        kind=component_kind,
                        module=self._module_for(relative, modules),
                        evidence=Evidence(relative, number, number),
                    ))
                pending.clear()
                continue

            if current_name:
                method = METHOD.search(stripped)
                if method:
                    handler = method.group(1)
                    for annotation, annotation_source_line in pending:
                        annotation_name = self._annotation_name(annotation)
                        methods = HTTP_ANNOTATIONS.get(annotation_name)
                        if annotation_name == "RequestMapping":
                            methods = re.findall(r"RequestMethod\.(\w+)", annotation) or ["ANY"]
                        if methods:
                            for endpoint_path in self._annotation_paths(annotation):
                                combined_path = self._join_path(
                                    feign_base if feign_target else controller_base,
                                    endpoint_path,
                                )
                                if feign_target:
                                    result.remote_calls.append(RemoteCall(
                                        protocol="http",
                                        target_service=feign_target,
                                        http_methods=methods,
                                        path=combined_path,
                                        caller=f"{qualified_name}.{handler}",
                                        evidence=Evidence(relative, annotation_source_line, number),
                                    ))
                                else:
                                    result.endpoints.append(HttpEndpoint(
                                        http_methods=methods,
                                        path=combined_path,
                                        controller=qualified_name,
                                        handler=handler,
                                        evidence=Evidence(relative, annotation_source_line, number),
                                    ))
                    for target in self._parameter_types(method.group(2)):
                        references.append(_Reference(qualified_name, target, number, relative))
                    pending.clear()
                    continue
                constructor = re.search(rf"\b{re.escape(current_name)}\s*\(([^)]*)\)", stripped)
                if constructor:
                    for target in self._parameter_types(constructor.group(1)):
                        references.append(_Reference(qualified_name, target, number, relative))
                    pending.clear()
                    continue
                field = FIELD.search(stripped)
                if field:
                    references.append(_Reference(qualified_name, field.group(1), number, relative))
                    pending.clear()
                    continue

            if stripped and not stripped.startswith(("//", "*", "/*")):
                pending.clear()

        self._parse_message_endpoints(source, relative, primary_qualified_name, result)
        self._parse_dubbo_endpoints(
            source, relative, package, primary_qualified_name, result
        )

    @staticmethod
    def _named_annotation_value(annotation: str, names: tuple[str, ...]) -> str:
        for name in names:
            match = re.search(rf"\b{re.escape(name)}\s*=\s*\"([^\"]+)\"", annotation)
            if match:
                return match.group(1).strip()
        if "value" in names:
            match = re.search(r"\(\s*\"([^\"]+)\"", annotation)
            if match:
                return match.group(1).strip()
        return ""

    def _parse_service_identities(self, root: Path, result: JavaAnalysis) -> None:
        names = {"application.yml", "application.yaml", "application.properties", "bootstrap.yml", "bootstrap.yaml", "bootstrap.properties"}
        seen: set[str] = set()
        for path in sorted(item for item in root.rglob("*") if item.name in names):
            if any(part in {".git", "target", "build"} for part in path.parts):
                continue
            try:
                source = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            match = re.search(
                r"^\s*spring\.application\.name\s*[=:]\s*['\"]?([^\s#'\"]+)",
                source, re.MULTILINE,
            )
            if match is None:
                match = re.search(
                    r"(?ms)^spring:\s*\n(?:^[ \t]+[^\n]*\n)*?^[ \t]+application:\s*\n(?:^[ \t]+[^\n]*\n)*?^[ \t]+name:\s*['\"]?([^\s#'\"]+)",
                    source,
                )
            if match is None:
                continue
            name = match.group(1).strip()
            if name in seen or name.startswith("${"):
                continue
            seen.add(name)
            relative = path.relative_to(root).as_posix()
            line = source.count("\n", 0, match.start(1)) + 1
            result.service_identities.append(ServiceIdentity(
                name=name, source="spring.application.name",
                evidence=Evidence(relative, line, line),
            ))

    def _parse_message_endpoints(
        self, source: str, relative: str, qualified_name: str, result: JavaAnalysis,
    ) -> None:
        patterns = [
            ("kafka", "consumer", r"@KafkaListener\s*\([^)]*?topics?\s*=\s*(?:\{\s*)?\"([^\"]+)\""),
            ("rocketmq", "consumer", r"@RocketMQMessageListener\s*\([^)]*?topic\s*=\s*\"([^\"]+)\""),
            ("kafka", "producer", r"\b(?:kafkaTemplate|KafkaTemplate)\s*\.\s*send\s*\(\s*\"([^\"]+)\""),
            ("rocketmq", "producer", r"\b(?:rocketMQTemplate|RocketMQTemplate)\s*\.\s*(?:syncSend|asyncSend|sendOneWay)\s*\(\s*\"([^\"]+)\""),
        ]
        for broker, direction, pattern in patterns:
            for match in re.finditer(pattern, source, re.DOTALL):
                line = source.count("\n", 0, match.start()) + 1
                handler = self._following_method_name(source, match.end()) or qualified_name
                result.message_endpoints.append(MessageEndpoint(
                    broker=broker, direction=direction,
                    destination=match.group(1).split(":", 1)[0],
                    handler=f"{qualified_name}.{handler}" if handler != qualified_name else qualified_name,
                    evidence=Evidence(relative, line, line),
                ))

    @staticmethod
    def _following_method_name(source: str, offset: int) -> str:
        match = METHOD.search(source[offset:offset + 1200])
        return match.group(1) if match else ""

    def _parse_dubbo_endpoints(
        self, source: str, relative: str, package: str,
        qualified_name: str, result: JavaAnalysis,
    ) -> None:
        imports = {
            value.rsplit(".", 1)[-1]: value
            for value in re.findall(r"^\s*import\s+([\w.]+)\s*;", source, re.MULTILINE)
        }
        has_legacy_reference = any(
            value.endswith(".dubbo.config.annotation.Reference") for value in imports.values()
        )
        has_legacy_service = any(
            value.endswith(".dubbo.config.annotation.Service") for value in imports.values()
        )

        reference_names = ["DubboReference"]
        service_names = ["DubboService"]
        if has_legacy_reference:
            reference_names.append("Reference")
        if has_legacy_service:
            service_names.append("Service")

        for annotation_name in reference_names:
            pattern = re.compile(
                rf"@{annotation_name}\s*(\([^)]*\))?\s*"
                r"(?:private|protected|public)?\s*(?:final\s+)?([\w.]+)(?:<[^;]+>)?\s+(\w+)\s*;",
                re.DOTALL,
            )
            for match in pattern.finditer(source):
                attributes = match.group(1) or ""
                interface = self._dubbo_interface(
                    attributes, match.group(2), imports, package
                )
                line = source.count("\n", 0, match.start()) + 1
                result.rpc_endpoints.append(RpcEndpoint(
                    protocol="dubbo", direction="consumer", interface=interface,
                    group=self._named_annotation_value(attributes, ("group",)),
                    version=self._named_annotation_value(attributes, ("version",)),
                    symbol=f"{qualified_name}.{match.group(3)}",
                    evidence=Evidence(relative, line, line),
                ))

        for annotation_name in service_names:
            pattern = re.compile(
                rf"@{annotation_name}\s*(\([^)]*\))?\s*"
                r"(?:public\s+)?class\s+(\w+)[^{]*?\bimplements\s+([\w.]+)",
                re.DOTALL,
            )
            for match in pattern.finditer(source):
                attributes = match.group(1) or ""
                interface = self._dubbo_interface(
                    attributes, match.group(3), imports, package
                )
                line = source.count("\n", 0, match.start()) + 1
                result.rpc_endpoints.append(RpcEndpoint(
                    protocol="dubbo", direction="provider", interface=interface,
                    group=self._named_annotation_value(attributes, ("group",)),
                    version=self._named_annotation_value(attributes, ("version",)),
                    symbol=qualified_name,
                    evidence=Evidence(relative, line, line),
                ))

    @staticmethod
    def _dubbo_interface(
        attributes: str, declared_type: str, imports: dict[str, str], package: str,
    ) -> str:
        class_match = re.search(
            r"\binterfaceClass\s*=\s*([\w.]+)\.class", attributes
        )
        name_match = re.search(r"\binterfaceName\s*=\s*\"([^\"]+)\"", attributes)
        value = (
            class_match.group(1) if class_match else
            name_match.group(1) if name_match else declared_type
        )
        if "." in value:
            return value
        return imports.get(value, f"{package}.{value}" if package else value)

    def _parse_annotated_sql(
        self, lines: list[str], namespace: str, relative: str, result: JavaAnalysis
    ) -> None:
        index = 0
        while index < len(lines):
            stripped = lines[index].strip()
            match = re.match(r"@(Select|Insert|Update|Delete)\b", stripped)
            if not match:
                index += 1
                continue
            command = match.group(1).upper()
            annotation_line = index + 1
            annotation = stripped
            while self._parenthesis_balance(annotation) > 0 and index + 1 < len(lines):
                index += 1
                annotation += " " + lines[index].strip()

            declaration_parts: list[str] = []
            declaration_end = index + 1
            lookahead = index + 1
            while lookahead < len(lines) and lookahead <= index + 40:
                part = lines[lookahead].strip()
                declaration_parts.append(part)
                declaration_end = lookahead + 1
                if ";" in part or "{" in part:
                    break
                lookahead += 1
            method = METHOD.search(" ".join(declaration_parts))
            sql = self._annotation_sql(annotation)
            if method and sql:
                statement_id = method.group(1)
                result.sql_statements.append(SqlStatement(
                    namespace=namespace,
                    statement_id=statement_id,
                    command=command,
                    sql=sql,
                    tables=self._sql_tables(sql),
                    evidence=Evidence(relative, annotation_line, declaration_end),
                ))
                result.relations.append(CodeRelation(
                    source=f"{namespace}.{statement_id}",
                    target=f"{relative}#L{annotation_line}",
                    kind="mybatis-statement",
                    evidence=Evidence(relative, annotation_line, declaration_end),
                ))
            index = max(index + 1, lookahead)

    @staticmethod
    def _parenthesis_balance(text: str) -> int:
        balance = 0
        quoted = False
        escaped = False
        for char in text:
            if escaped:
                escaped = False
                continue
            if char == "\\" and quoted:
                escaped = True
            elif char == '"':
                quoted = not quoted
            elif not quoted and char == "(":
                balance += 1
            elif not quoted and char == ")":
                balance -= 1
        return balance

    @staticmethod
    def _annotation_sql(annotation: str) -> str:
        fragments: list[str] = []
        for token in re.findall(r'"(?:\\.|[^"\\])*"', annotation):
            try:
                value = ast.literal_eval(token)
            except (SyntaxError, ValueError):
                value = token[1:-1]
            fragments.append(value)
        return " ".join("".join(fragments).split())

    @staticmethod
    def _parameter_types(parameters: str) -> list[str]:
        types: list[str] = []
        for parameter in parameters.split(","):
            cleaned = re.sub(r"@\w+(?:\([^)]*\))?", "", parameter).strip()
            match = re.match(r"(?:final\s+)?(?:[\w.]+\.)?([A-Z]\w*)(?:<.*>)?\s+\w+", cleaned)
            if match:
                types.append(match.group(1))
        return types

    @staticmethod
    def _resolve_relations(result: JavaAnalysis, references: list[_Reference]) -> None:
        by_name: dict[str, list[JavaComponent]] = {}
        for component in result.components:
            by_name.setdefault(component.name, []).append(component)
        seen: set[tuple[str, str, str, int]] = set()
        for reference in references:
            targets = by_name.get(reference.target_name, [])
            if len(targets) != 1 or targets[0].qualified_name == reference.source:
                continue
            target = targets[0]
            kind = {
                "service": "calls-service",
                "mapper": "uses-mapper",
                "controller": "depends-on-controller",
                "remote-client": "calls-remote-client",
            }[target.kind]
            key = (reference.source, target.qualified_name, kind, reference.line)
            if key in seen:
                continue
            seen.add(key)
            result.relations.append(CodeRelation(
                source=reference.source,
                target=target.qualified_name,
                kind=kind,
                evidence=Evidence(reference.path, reference.line, reference.line),
            ))

    def _parse_mapper_xml(self, root: Path, path: Path, result: JavaAnalysis) -> None:
        try:
            source = path.read_text(encoding="utf-8", errors="replace")
            xml_root = ET.fromstring(source)
        except (OSError, ET.ParseError):
            return
        if xml_root.tag.rsplit("}", 1)[-1] != "mapper":
            return
        namespace = xml_root.attrib.get("namespace", "").strip()
        if not namespace:
            return
        relative = path.relative_to(root).as_posix()
        for statement in xml_root:
            command = statement.tag.rsplit("}", 1)[-1].lower()
            if command not in {"select", "insert", "update", "delete"}:
                continue
            statement_id = statement.attrib.get("id", "").strip()
            if not statement_id:
                continue
            sql = " ".join(" ".join(statement.itertext()).split())
            line = self._xml_statement_line(source, command, statement_id)
            result.sql_statements.append(SqlStatement(
                namespace=namespace,
                statement_id=statement_id,
                command=command.upper(),
                sql=sql,
                tables=self._sql_tables(sql),
                evidence=Evidence(relative, line, line),
            ))
            result.relations.append(CodeRelation(
                source=f"{namespace}.{statement_id}",
                target=f"{relative}#{statement_id}",
                kind="mybatis-statement",
                evidence=Evidence(relative, line, line),
            ))

    @staticmethod
    def _xml_statement_line(source: str, command: str, statement_id: str) -> int:
        pattern = re.compile(
            rf"<{command}\b[^>]*\bid\s*=\s*['\"]{re.escape(statement_id)}['\"]",
            re.IGNORECASE,
        )
        match = pattern.search(source)
        return source.count("\n", 0, match.start()) + 1 if match else 1

    @staticmethod
    def _sql_tables(sql: str) -> list[str]:
        tables = re.findall(
            r"\b(?:from|join|update|into|delete\s+from)\s+([`\w.]+)", sql, re.IGNORECASE
        )
        return sorted({table.strip("`") for table in tables})
