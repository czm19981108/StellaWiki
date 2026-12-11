from __future__ import annotations

import ast
import json
import os
import re
import tomllib
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import replace
from pathlib import Path

from stellawiki.domain.models import BuildSystem, CodeRelation, Evidence, JavaAnalysis, ProjectProfile, SourceStatistics
from stellawiki.analyzers.java import JavaAnalyzer
from stellawiki.analyzers.python import PythonAnalyzer
from stellawiki.analyzers.frontend import FrontendAnalyzer


IGNORED_DIRECTORIES = {
    ".git",
    ".gradle",
    ".idea",
    ".mypy_cache",
    ".next",
    ".pytest_cache",
    ".tox",
    ".venv",
    "__pycache__",
    "build",
    "coverage",
    "dist",
    "node_modules",
    "target",
    "vendor",
}

LANGUAGE_BY_SUFFIX = {
    ".java": "java",
    ".py": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".vue": "vue",
    ".go": "go",
    ".rs": "rust",
    ".cs": "csharp",
    ".php": "php",
    ".kt": "kotlin",
}

# Curated technology labels; these include frameworks, SDKs, model libraries and stores.
PYTHON_TECHNOLOGIES = {
    "fastapi": "fastapi", "django": "django", "flask": "flask",
    "langchain": "langchain", "langchain-core": "langchain",
    "langgraph": "langgraph", "agentuniverse": "agentuniverse",
    "torch": "pytorch", "paddlepaddle": "paddlepaddle",
    "paddlepaddle-gpu": "paddlepaddle", "transformers": "transformers",
    "openai": "openai", "elasticsearch": "elasticsearch",
    "tensorflow": "tensorflow", "tensorflow-cpu": "tensorflow",
    "tensorflow-intel": "tensorflow", "agentscope": "agentscope",
    "pymilvus": "milvus", "milvus-lite": "milvus",
    "faiss-cpu": "faiss", "faiss-gpu": "faiss", "chromadb": "chromadb",
    "autogen": "autogen", "pyautogen": "autogen",
    "autogen-agentchat": "autogen", "autogen-core": "autogen",
    "llama-index": "llamaindex", "llama-index-core": "llamaindex",
    "vllm": "vllm", "dashscope": "dashscope", "fastmcp": "fastmcp",
    "mcp": "mcp", "ollama": "ollama", "anthropic": "anthropic",
    "dspy": "dspy", "dspy-ai": "dspy", "qdrant-client": "qdrant",
    "crewai": "crewai", "haystack-ai": "haystack", "litellm": "litellm",
    "pydantic-ai": "pydantic-ai", "smolagents": "smolagents",
    "sentence-transformers": "sentence-transformers",
}


class RepositoryProfiler:
    """Cheap, non-executing repository inventory used before deep analysis."""

    def profile(self, root: str | Path) -> ProjectProfile:
        repo_root = Path(root).resolve()
        if not repo_root.is_dir():
            raise ValueError(f"repository directory does not exist: {repo_root}")

        counters: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        for current_root, directories, filenames in os.walk(repo_root):
            directories[:] = sorted(
                name for name in directories if name not in IGNORED_DIRECTORIES
            )
            for filename in filenames:
                path = Path(current_root, filename)
                language = LANGUAGE_BY_SUFFIX.get(path.suffix.lower())
                if language is None:
                    continue
                counters[language][0] += 1
                try:
                    counters[language][1] += path.stat().st_size
                except OSError:
                    pass

        profile = ProjectProfile(
            root=str(repo_root),
            languages={
                language: SourceStatistics(files=values[0], bytes=values[1])
                for language, values in sorted(counters.items())
            },
        )
        self._profile_maven(repo_root, profile)
        self._profile_gradle(repo_root, profile)
        self._profile_python(repo_root, profile)
        self._profile_frontend(repo_root, profile)
        profile.build_systems = list(dict.fromkeys(profile.build_systems))
        profile.frameworks = sorted(set(profile.frameworks))
        profile.modules = sorted(set(profile.modules))
        profile.dependencies = sorted(set(profile.dependencies))
        analyses: list[JavaAnalysis] = []
        failed_languages: set[str] = set()
        if "java" in profile.languages:
            profile.java_analysis = JavaAnalyzer().analyze(repo_root, profile.modules)
            analyses.append(profile.java_analysis)
            if profile.java_analysis.warnings:
                failed_languages.add("java")
        if "python" in profile.languages:
            python_analysis = PythonAnalyzer().analyze(repo_root, profile.modules)
            analyses.append(python_analysis)
            if python_analysis.warnings:
                failed_languages.add("python")
        if any(language in profile.languages for language in ("vue", "javascript", "typescript")):
            frontend_analysis = FrontendAnalyzer().analyze(repo_root, profile.modules)
            analyses.append(frontend_analysis)
            if frontend_analysis.warnings:
                failed_languages.update({"vue", "javascript", "typescript"})
        if analyses and (len(analyses) > 1 or profile.java_analysis is None):
            merged = JavaAnalysis()
            for analysis in analyses:
                for name in (
                    "components", "endpoints", "service_identities", "remote_calls",
                    "message_endpoints", "rpc_endpoints", "relations", "sql_statements",
                    "page_routes", "warnings",
                ):
                    getattr(merged, name).extend(getattr(analysis, name))
            self._link_frontend_to_backend(merged)
            self._resolve_internal_relations(merged)
            profile.code_analysis = merged
        for language, stats in profile.languages.items():
            supported = language in {"java", "python", "javascript", "typescript", "vue"}
            profile.analysis_coverage[language] = {
                "status": ("partial" if language in failed_languages else "analyzed")
                if supported else "not_analyzed",
                "files": stats.files,
                "scope": "common_static_patterns" if supported else "none",
            }
        return profile

    @staticmethod
    def _resolve_internal_relations(analysis: JavaAnalysis) -> None:
        names = {item.qualified_name for item in analysis.components}
        suffixes: dict[str, list[str]] = defaultdict(list)
        for name in names:
            parts = name.split(".")
            for index in range(1, len(parts)):
                suffixes[".".join(parts[index:])].append(name)
        resolved = []
        for relation in analysis.relations:
            if relation.target in names:
                resolved.append(relation)
                continue
            matches = suffixes.get(relation.target, [])
            resolved.append(replace(relation, target=matches[0]) if len(matches) == 1 else relation)
        analysis.relations = resolved

    @staticmethod
    def _link_frontend_to_backend(analysis: JavaAnalysis) -> None:
        def normalized(value: str) -> str:
            return re.sub(r"\{[^}/]+\}|:[A-Za-z_]\w*", "{}", value).rstrip("/") or "/"

        endpoints = {(normalized(endpoint.path), method): endpoint
                     for endpoint in analysis.endpoints for method in endpoint.http_methods}
        for call in analysis.remote_calls:
            if not call.evidence.path.endswith((".vue", ".js", ".jsx", ".ts", ".tsx")):
                continue
            if not call.path.startswith("/"):
                continue
            for method in call.http_methods:
                endpoint = endpoints.get((normalized(call.path), method))
                if endpoint:
                    analysis.relations.append(CodeRelation(
                        call.caller, f"{endpoint.controller}.{endpoint.handler}",
                        "frontend-http", call.evidence,
                    ))

    @staticmethod
    def _manifest_paths(root: Path, names: set[str]) -> list[Path]:
        matches: list[Path] = []
        for current_root, directories, filenames in os.walk(root):
            directories[:] = sorted(
                name for name in directories if name not in IGNORED_DIRECTORIES
            )
            for filename in filenames:
                if filename in names:
                    matches.append(Path(current_root, filename))
        return sorted(matches)

    @staticmethod
    def _relative(root: Path, path: Path) -> str:
        return path.relative_to(root).as_posix()

    def _profile_maven(self, root: Path, profile: ProjectProfile) -> None:
        poms = self._manifest_paths(root, {"pom.xml"})
        if not poms:
            return
        profile.build_systems.append(BuildSystem.MAVEN)
        for pom in poms:
            relative_pom = self._relative(root, pom)
            profile.evidence.append(Evidence(path=relative_pom))
            try:
                tree = ET.parse(pom)
                xml_root = tree.getroot()
            except (ET.ParseError, OSError) as exc:
                profile.warnings.append(f"unable to parse {relative_pom}: {exc}")
                continue

            namespace = ""
            if xml_root.tag.startswith("{"):
                namespace = xml_root.tag.split("}", 1)[0] + "}"

            modules = xml_root.find(f"{namespace}modules")
            if modules is not None:
                base = pom.parent.relative_to(root)
                for module in modules.findall(f"{namespace}module"):
                    if module.text and module.text.strip():
                        profile.modules.append((base / module.text.strip()).as_posix())

            for dependency in xml_root.findall(f".//{namespace}dependency"):
                group = dependency.findtext(f"{namespace}groupId", default="").strip()
                artifact = dependency.findtext(f"{namespace}artifactId", default="").strip()
                if group and artifact:
                    coordinate = f"{group}:{artifact}"
                    profile.dependencies.append(coordinate)
                    self._infer_java_framework(coordinate, profile)

            parent_artifact = xml_root.findtext(
                f"{namespace}parent/{namespace}artifactId", default=""
            ).strip()
            if "spring-boot" in parent_artifact:
                profile.frameworks.append("spring-boot")

    def _profile_gradle(self, root: Path, profile: ProjectProfile) -> None:
        candidates = {"build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts"}
        found = self._manifest_paths(root, candidates)
        if found:
            profile.build_systems.append(BuildSystem.GRADLE)
            profile.evidence.extend(Evidence(path=self._relative(root, path)) for path in found)

    def _profile_python(self, root: Path, profile: ProjectProfile) -> None:
        candidates = {"pyproject.toml", "requirements.txt", "setup.py"}
        found = self._manifest_paths(root, candidates)
        if not found:
            return
        profile.build_systems.append(BuildSystem.PYTHON)
        profile.evidence.extend(Evidence(path=self._relative(root, path)) for path in found)
        profile.modules.extend(self._relative(root, path.parent) for path in found
                               if path.parent != root)
        packages: set[str] = set()
        for path in found:
            try:
                packages.update(self._python_packages(path))
            except (OSError, ValueError, SyntaxError) as exc:
                profile.warnings.append(f"unable to parse {self._relative(root, path)}: {exc}")
        profile.frameworks.extend(
            PYTHON_TECHNOLOGIES[package]
            for package in packages if package in PYTHON_TECHNOLOGIES
        )
        if "mcp" in packages or "fastmcp" in packages:
            self._profile_mcp_roles(root, profile)

    @staticmethod
    def _python_packages(path: Path) -> set[str]:
        def add(spec: str) -> None:
            match = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", spec)
            if match:
                packages.add(re.sub(r"[-_.]+", "-", match.group(1)).lower())

        packages: set[str] = set()
        if path.name == "pyproject.toml":
            config = tomllib.loads(path.read_text(encoding="utf-8"))
            project = config.get("project", {})
            for spec in project.get("dependencies", []):
                add(spec)
            for group in project.get("optional-dependencies", {}).values():
                for spec in group:
                    add(spec)
            for group in config.get("dependency-groups", {}).values():
                for spec in group:
                    if isinstance(spec, str):
                        add(spec)
            poetry = config.get("tool", {}).get("poetry", {})
            for name in poetry.get("dependencies", {}):
                add(name)
            for group in poetry.get("group", {}).values():
                for name in group.get("dependencies", {}):
                    add(name)
        elif path.name == "requirements.txt":
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip() and not line.lstrip().startswith(("#", "-")):
                    add(line.split("#", 1)[0])
        else:  # setup.py: inspect literal dependency lists without executing the script.
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.keyword) or node.arg not in {"install_requires", "extras_require"}:
                    continue
                try:
                    value = ast.literal_eval(node.value)
                except (ValueError, TypeError, SyntaxError):
                    continue
                groups = value.values() if isinstance(value, dict) else [value]
                for group in groups:
                    if isinstance(group, (list, tuple)):
                        for spec in group:
                            if isinstance(spec, str):
                                add(spec)
        return packages

    def _profile_mcp_roles(self, root: Path, profile: ProjectProfile) -> None:
        roles: set[str] = set()
        for current_root, directories, filenames in os.walk(root):
            directories[:] = sorted(
                name for name in directories if name not in IGNORED_DIRECTORIES
            )
            for filename in filenames:
                if not filename.endswith(".py"):
                    continue
                try:
                    source = Path(current_root, filename).read_text(
                        encoding="utf-8", errors="replace"
                    )
                    tree = ast.parse(source)
                except (OSError, SyntaxError):
                    continue
                for node in ast.walk(tree):
                    if isinstance(node, ast.ImportFrom):
                        module = node.module or ""
                        names = {alias.name for alias in node.names}
                        if module.startswith("mcp.server") or (
                            module in {"mcp", "fastmcp"} and "FastMCP" in names
                        ):
                            roles.add("mcp-server")
                        if module.startswith("mcp.client") or (
                            module in {"mcp", "fastmcp"}
                            and names.intersection({"Client", "ClientSession"})
                        ):
                            roles.add("mcp-client")
                    elif isinstance(node, ast.Import):
                        if any(alias.name.startswith("mcp.server") for alias in node.names):
                            roles.add("mcp-server")
                        if any(alias.name.startswith("mcp.client") for alias in node.names):
                            roles.add("mcp-client")
                if len(roles) == 2:
                    profile.frameworks.extend(sorted(roles))
                    return
        profile.frameworks.extend(sorted(roles))

    def _profile_frontend(self, root: Path, profile: ProjectProfile) -> None:
        package_files = self._manifest_paths(root, {"package.json"})
        if not package_files:
            return
        profile.build_systems.append(BuildSystem.NPM)
        for package_json in package_files:
            if package_json.parent != root:
                profile.modules.append(self._relative(root, package_json.parent))
            relative_package = self._relative(root, package_json)
            profile.evidence.append(Evidence(path=relative_package))
            try:
                package = json.loads(package_json.read_text(encoding="utf-8", errors="replace"))
            except (json.JSONDecodeError, OSError) as exc:
                profile.warnings.append(f"unable to parse {relative_package}: {exc}")
                continue
            dependencies = {
                **package.get("dependencies", {}),
                **package.get("devDependencies", {}),
            }
            profile.dependencies.extend(f"npm:{name}" for name in dependencies)
            for package_name, framework in (
                ("next", "nextjs"),
                ("react", "react"),
                ("vue", "vue"),
                ("vue-router", "vue-router"),
                ("@vue/cli-plugin-router", "vue-router"),
                ("vuex", "vuex"),
                ("@vue/cli-plugin-vuex", "vuex"),
                ("pinia", "pinia"),
                ("ant-design-vue", "ant-design-vue"),
                ("@vue/cli-service", "vue-cli"),
                ("vite", "vite"),
                ("echarts", "echarts"),
                ("@angular/core", "angular"),
            ):
                if package_name in dependencies:
                    profile.frameworks.append(framework)

    @staticmethod
    def _infer_java_framework(coordinate: str, profile: ProjectProfile) -> None:
        rules = {
            "org.springframework.boot:": "spring-boot",
            "org.mybatis:": "mybatis",
            "org.mybatis.spring.boot:": "mybatis",
            "org.springframework.cloud:spring-cloud-starter-openfeign": "openfeign",
            "org.apache.rocketmq:": "rocketmq",
            "org.springframework.kafka:": "kafka",
            "org.projectlombok:lombok": "lombok",
            "org.mapstruct:": "mapstruct",
        }
        for prefix, framework in rules.items():
            if coordinate.startswith(prefix):
                profile.frameworks.append(framework)
