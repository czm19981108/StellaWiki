"""Conservative Vue and React source facts with file and line evidence."""

from __future__ import annotations

import os
import re
from pathlib import Path

from stellawiki.domain.models import (
    CodeRelation, Evidence, JavaAnalysis, JavaComponent, PageRoute, RemoteCall,
)


IGNORED_DIRECTORIES = {".git", ".next", "build", "coverage", "dist", "node_modules", "vendor"}
FRONTEND_SUFFIXES = {".vue", ".js", ".jsx", ".ts", ".tsx"}
VUE_ROUTE = re.compile(r"\bpath\s*:\s*['\"]([^'\"]+)['\"][^{}]{0,280}?\bcomponent\s*:\s*([\w.]+)", re.S)
REACT_ROUTE = re.compile(r"<Route\b[^>]*?\bpath\s*=\s*['\"]([^'\"]+)['\"][^>]*?\bcomponent\s*=\s*\{([\w.]+)\}", re.S)
REACT_ROUTE_COMPONENT_FIRST = re.compile(r"<Route\b[^>]*?\bcomponent\s*=\s*\{([\w.]+)\}[^>]*?\bpath\s*=\s*['\"]([^'\"]+)['\"]", re.S)
REACT_ROUTE_ELEMENT = re.compile(r"<Route\b[^>]*?\bpath\s*=\s*['\"]([^'\"]+)['\"][^>]*?\belement\s*=\s*\{\s*<([A-Z]\w*)\b", re.S)
VUE_LAZY_ROUTE = re.compile(r"\bpath\s*:\s*['\"]([^'\"]+)['\"][^{}]{0,280}?\bcomponent\s*:\s*\(\s*\)\s*=>\s*import\s*\(\s*['\"]([^'\"]+)['\"]", re.S)
JS_CALL = re.compile(r"\b([\w.]+)\.(get|post|put|patch|delete)\s*\(\s*([`'\"])(.*?)\3", re.S | re.I)
FETCH_CALL = re.compile(r"\bfetch\s*\(\s*([`'\"])(.*?)\1", re.S)
IMPORT = re.compile(r"\bimport\s+(?:[\w{}*,\s]+?\s+from\s+)?['\"](\.{1,2}/[^'\"]+)['\"]")
FUNCTION = re.compile(r"\b(?:export\s+)?(?:default\s+)?function\s+([A-Z]\w*)\s*\(|\bclass\s+([A-Z]\w*)\s+extends\s+(?:React\.)?Component\b")
ARROW_COMPONENT = re.compile(r"\b(?:export\s+)?const\s+([A-Z]\w*)\s*=\s*(?:\([^)]*\)|\w+)\s*=>")


def _line(source: str, offset: int) -> int:
    return source.count("\n", 0, offset) + 1


def _module_for(path: str, modules: list[str]) -> str:
    matches = [item for item in modules if path.startswith(item + "/")]
    return max(matches, key=len) if matches else "."


def _path(value: str) -> str:
    return re.sub(r"\$\{[^}]+\}", "{dynamic}", value)


class FrontendAnalyzer:
    def analyze(self, root: Path, modules: list[str]) -> JavaAnalysis:
        result = JavaAnalysis()
        paths: list[Path] = []
        for current, directories, filenames in os.walk(root):
            directories[:] = sorted(item for item in directories if item not in IGNORED_DIRECTORIES)
            paths.extend(Path(current, name) for name in filenames
                         if Path(name).suffix.lower() in FRONTEND_SUFFIXES)
        for path in sorted(paths):
            relative = path.relative_to(root).as_posix()
            try:
                source = path.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                result.warnings.append(f"unable to read {relative}: {type(exc).__name__}")
                continue
            self._parse_file(relative, source, result, modules)
        return result

    @staticmethod
    def _parse_file(path: str, source: str, result: JavaAnalysis,
                    modules: list[str]) -> None:
        module = _module_for(path, modules)
        file_symbol = path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        if path.endswith(".vue"):
            result.components.append(JavaComponent(
                path, file_symbol, "vue-component", module, Evidence(path, 1, 1),
            ))
        elif path.endswith((".jsx", ".tsx")):
            declarations = {match.group(1) or match.group(2): match.start()
                            for match in FUNCTION.finditer(source)}
            if re.search(r"<[A-Z][A-Za-z0-9]*\b", source):
                declarations.update({match.group(1): match.start()
                                     for match in ARROW_COMPONENT.finditer(source)})
            for name, offset in sorted(declarations.items()):
                line = _line(source, offset)
                result.components.append(JavaComponent(
                    f"{path}:{name}", name, "react-component", module,
                    Evidence(path, line, line),
                ))
        for match in VUE_ROUTE.finditer(source):
            line = _line(source, match.start())
            result.page_routes.append(PageRoute(
                match.group(1), match.group(2), "vue-router", Evidence(path, line, line),
            ))
        for match in VUE_LAZY_ROUTE.finditer(source):
            line = _line(source, match.start())
            result.page_routes.append(PageRoute(
                match.group(1), match.group(2), "vue-router", Evidence(path, line, line),
            ))
        for match in REACT_ROUTE.finditer(source):
            line = _line(source, match.start())
            result.page_routes.append(PageRoute(
                match.group(1), match.group(2), "react-router", Evidence(path, line, line),
            ))
        for match in REACT_ROUTE_COMPONENT_FIRST.finditer(source):
            line = _line(source, match.start())
            result.page_routes.append(PageRoute(
                match.group(2), match.group(1), "react-router", Evidence(path, line, line),
            ))
        for match in REACT_ROUTE_ELEMENT.finditer(source):
            line = _line(source, match.start())
            result.page_routes.append(PageRoute(
                match.group(1), match.group(2), "react-router", Evidence(path, line, line),
            ))
        for match in JS_CALL.finditer(source):
            receiver, method, _, url = match.groups()
            if receiver.lower() not in {"axios", "api", "adminapi", "client", "http", "request"}:
                continue
            if "\n" in url or len(url) > 500:
                continue
            line = _line(source, match.start())
            result.remote_calls.append(RemoteCall(
                "http", "unknown", [method.upper()], _path(url), file_symbol,
                Evidence(path, line, line),
            ))
        for match in FETCH_CALL.finditer(source):
            url = match.group(2)
            if "\n" in url or len(url) > 500:
                continue
            line = _line(source, match.start())
            result.remote_calls.append(RemoteCall(
                "http", "unknown", ["UNKNOWN"], _path(url), file_symbol,
                Evidence(path, line, line),
            ))
        for match in IMPORT.finditer(source):
            line = _line(source, match.start())
            result.relations.append(CodeRelation(
                path, match.group(1), "imports", Evidence(path, line, line),
            ))
