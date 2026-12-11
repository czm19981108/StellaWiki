"""Source-grounded Python facts. Parsing never imports or executes repository code."""

from __future__ import annotations

import ast
import os
import re
from pathlib import Path

from stellawiki.domain.models import (
    CodeRelation, Evidence, HttpEndpoint, JavaAnalysis, JavaComponent,
    MessageEndpoint, RemoteCall, SqlStatement,
)

HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}
IGNORED_DIRECTORIES = {".git", ".venv", "__pycache__", "build", "dist", "node_modules", "vendor"}
SQL_COMMAND = re.compile(r"^\s*(SELECT|INSERT|UPDATE|DELETE|WITH|CREATE|ALTER|DROP)\b", re.I)
SQL_TABLE = re.compile(r"\b(?:FROM|JOIN|INTO|UPDATE)\s+([\w.]+)", re.I)
REDIS_OPERATIONS = {
    "lpush": "producer", "rpush": "producer", "xadd": "producer",
    "publish": "producer", "blpop": "consumer", "brpop": "consumer",
    "xread": "consumer", "subscribe": "consumer",
}


def _literal(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(part.value if isinstance(part, ast.Constant) and isinstance(part.value, str)
                       else "{dynamic}" for part in node.values)
    return None


def _name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_name(node.value)}.{node.attr}".strip(".")
    return ""


def _module_for(path: str, modules: list[str]) -> str:
    matches = [item for item in modules if path.startswith(item + "/")]
    return max(matches, key=len) if matches else "."


class PythonAnalyzer:
    def analyze(self, root: Path, modules: list[str]) -> JavaAnalysis:
        result = JavaAnalysis()
        paths: list[Path] = []
        for current, directories, filenames in os.walk(root):
            directories[:] = sorted(item for item in directories if item not in IGNORED_DIRECTORIES)
            paths.extend(Path(current, name) for name in filenames if name.endswith(".py"))
        for path in sorted(paths):
            relative = path.relative_to(root).as_posix()
            try:
                source = path.read_text(encoding="utf-8", errors="replace")
                tree = ast.parse(source, filename=relative)
            except (OSError, SyntaxError) as exc:
                result.warnings.append(f"unable to parse {relative}: {type(exc).__name__}")
                continue
            self._parse_file(relative, tree, result, modules)
        return result

    def _parse_file(self, path: str, tree: ast.Module, result: JavaAnalysis,
                    modules: list[str]) -> None:
        namespace = path.removesuffix(".py").replace("/", ".")
        module = _module_for(path, modules)
        imports: dict[str, str] = {}
        parents = {child: parent for parent in ast.walk(tree)
                   for child in ast.iter_child_nodes(parent)}
        for node in tree.body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports[alias.asname or alias.name.split(".")[0]] = alias.name
            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    imports[alias.asname or alias.name] = f"{node.module or ''}.{alias.name}"

        for node in tree.body:
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                kind = "class" if isinstance(node, ast.ClassDef) else "function"
                if isinstance(node, ast.ClassDef) and node.name.lower().endswith("service"):
                    kind = "service"
                is_handler = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(
                    isinstance(decorator, ast.Call)
                    and _name(decorator.func).rsplit(".", 1)[-1] in HTTP_METHODS | {"route"}
                    for decorator in node.decorator_list
                )
                is_service = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
                    "/service/" in f"/{path}" or path.rsplit("/", 1)[-1].endswith("_service.py")
                )
                if isinstance(node, ast.ClassDef) or is_handler or is_service:
                    qualified = f"{namespace}.{node.name}"
                    result.components.append(JavaComponent(
                        qualified, node.name, "handler" if is_handler else "service" if is_service else kind,
                        module, Evidence(path, node.lineno, node.lineno),
                    ))
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    self._routes(path, namespace, node, result)

        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            caller = self._enclosing_symbol(node, parents, namespace)
            operation = _name(node.func)
            short = operation.rsplit(".", 1)[-1]
            evidence = Evidence(path, node.lineno, getattr(node, "end_lineno", node.lineno))
            if short == "execute" and node.args:
                sql_node = node.args[0]
                if isinstance(sql_node, ast.Call) and _name(sql_node.func).rsplit(".", 1)[-1] == "text" and sql_node.args:
                    sql_node = sql_node.args[0]
                sql = _literal(sql_node)
                if sql and SQL_COMMAND.match(sql):
                    command = SQL_COMMAND.match(sql).group(1).upper()
                    tables = sorted(set(SQL_TABLE.findall(sql)))
                    result.sql_statements.append(SqlStatement(
                        caller, f"line-{node.lineno}", command, sql, tables, evidence,
                    ))
            if short in REDIS_OPERATIONS and node.args:
                destination = _literal(node.args[0])
                if destination:
                    result.message_endpoints.append(MessageEndpoint(
                        "redis", REDIS_OPERATIONS[short], destination, caller, evidence,
                    ))
            if short in HTTP_METHODS and "." in operation and node.args:
                receiver = operation.rsplit(".", 1)[0]
                package = imports.get(receiver, receiver)
                if package.split(".")[0] in {"requests", "httpx", "aiohttp"}:
                    target = _literal(node.args[0])
                    if target:
                        result.remote_calls.append(RemoteCall(
                            "http", "unknown", [short.upper()], target, caller, evidence,
                        ))
            if "." in operation:
                receiver, target = operation.rsplit(".", 1)
                imported = imports.get(receiver)
                if imported and imported.split(".")[0] not in {
                    "requests", "httpx", "aiohttp", "redis", "typing", "os", "sys",
                }:
                    result.relations.append(CodeRelation(
                        caller, f"{imported}.{target}", "calls", evidence,
                    ))

    @staticmethod
    def _enclosing_symbol(node: ast.AST, parents: dict[ast.AST, ast.AST], namespace: str) -> str:
        current = parents.get(node)
        while current is not None:
            if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return f"{namespace}.{current.name}"
            current = parents.get(current)
        return namespace

    @staticmethod
    def _routes(path: str, namespace: str, node: ast.FunctionDef | ast.AsyncFunctionDef,
                result: JavaAnalysis) -> None:
        for decorator in node.decorator_list:
            if not isinstance(decorator, ast.Call):
                continue
            operation = _name(decorator.func)
            method = operation.rsplit(".", 1)[-1].lower()
            if method not in HTTP_METHODS and method != "route":
                continue
            if "." not in operation:
                continue
            route = _literal(decorator.args[0]) if decorator.args else None
            if route is None:
                route = next((_literal(item.value) for item in decorator.keywords
                              if item.arg in {"path", "rule"}), None)
            if route is None:
                continue
            methods = [method.upper()] if method != "route" else ["GET"]
            if method == "route":
                for keyword in decorator.keywords:
                    if keyword.arg == "methods" and isinstance(keyword.value, (ast.List, ast.Tuple)):
                        methods = [value.upper() for item in keyword.value.elts
                                   if (value := _literal(item))]
            result.endpoints.append(HttpEndpoint(
                methods, route, namespace, node.name,
                Evidence(path, decorator.lineno, getattr(decorator, "end_lineno", decorator.lineno)),
            ))
