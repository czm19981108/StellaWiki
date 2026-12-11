import json
import tempfile
import unittest
from pathlib import Path

from stellawiki.analyzers import RepositoryProfiler
from stellawiki.domain.models import BuildSystem


class RepositoryProfilerTests(unittest.TestCase):
    def test_profiles_maven_multimodule_repository(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "pom.xml").write_text(
                """<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0">
  <modelVersion>4.0.0</modelVersion>
  <groupId>example</groupId><artifactId>demo</artifactId><version>1</version>
  <modules><module>service-a</module><module>service-b</module></modules>
  <dependencies>
    <dependency><groupId>org.mybatis</groupId><artifactId>mybatis</artifactId></dependency>
    <dependency><groupId>org.projectlombok</groupId><artifactId>lombok</artifactId></dependency>
  </dependencies>
</project>""",
                encoding="utf-8",
            )
            source = root / "service-a" / "src" / "main" / "java" / "Demo.java"
            source.parent.mkdir(parents=True)
            source.write_text("class Demo {}", encoding="utf-8")
            ignored = root / "target" / "Generated.java"
            ignored.parent.mkdir()
            ignored.write_text("class Generated {}", encoding="utf-8")

            profile = RepositoryProfiler().profile(root)

            self.assertIn(BuildSystem.MAVEN, profile.build_systems)
            self.assertEqual(["service-a", "service-b"], profile.modules)
            self.assertEqual(["lombok", "mybatis"], profile.frameworks)
            self.assertEqual(1, profile.languages["java"].files)

    def test_profiles_python_and_frontend_repository(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "pyproject.toml").write_text(
                '[project]\ndependencies = ["fastapi", "langchain-core"]', encoding="utf-8"
            )
            (root / "requirements.txt").write_text("langgraph>=0.2\n", encoding="utf-8")
            (root / "app.py").write_text("def main(): pass", encoding="utf-8")
            (root / "package.json").write_text(
                json.dumps({"dependencies": {"next": "15", "react": "19"}}),
                encoding="utf-8",
            )
            (root / "page.tsx").write_text(
                "export default function Page() {}", encoding="utf-8"
            )

            profile = RepositoryProfiler().profile(root)

            self.assertIn(BuildSystem.PYTHON, profile.build_systems)
            self.assertIn(BuildSystem.NPM, profile.build_systems)
            self.assertEqual(
                ["fastapi", "langchain", "langgraph", "nextjs", "react"],
                profile.frameworks,
            )
            self.assertEqual(1, profile.languages["python"].files)
            self.assertEqual(1, profile.languages["typescript"].files)

    def test_profiles_nested_backend_and_frontend_manifests(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            backend = root / "backend"
            frontend = root / "web"
            backend.mkdir()
            frontend.mkdir()
            (backend / "pyproject.toml").write_text(
                '[project]\ndependencies = ["fastapi"]', encoding="utf-8"
            )
            (frontend / "package.json").write_text(
                json.dumps({
                    "dependencies": {
                        "vue": "3", "vue-router": "4", "vuex": "4",
                        "ant-design-vue": "4", "echarts": "5", "axios": "1",
                    },
                    "devDependencies": {"@vue/cli-service": "5"},
                }),
                encoding="utf-8",
            )

            profile = RepositoryProfiler().profile(root)

            self.assertEqual([BuildSystem.PYTHON, BuildSystem.NPM], profile.build_systems)
            self.assertEqual(
                ["ant-design-vue", "echarts", "fastapi", "vue", "vue-cli", "vue-router", "vuex"],
                profile.frameworks,
            )
            self.assertEqual(
                ["backend/pyproject.toml", "web/package.json"],
                [evidence.path for evidence in profile.evidence],
            )

    def test_vue_cli_plugins_identify_router_and_state_management(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "package.json").write_text(
                json.dumps({"devDependencies": {
                    "@vue/cli-plugin-router": "5", "@vue/cli-plugin-vuex": "5",
                }}),
                encoding="utf-8",
            )

            profile = RepositoryProfiler().profile(root)

            self.assertEqual(["vue-router", "vuex"], profile.frameworks)

    def test_identifies_ai_stack_from_declared_python_packages(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "pyproject.toml").write_text(
                '[project]\ndependencies = ["agentUniverse", "torch", "paddlepaddle", '
                '"transformers", "openai", "elasticsearch", "tensorflow", '
                '"agentscope", "pymilvus", "faiss-cpu", "chromadb", '
                '"autogen-agentchat", "llama-index-core", "vllm", "dashscope", '
                '"fastmcp", "mcp", "ollama", "anthropic", "dspy-ai", '
                '"qdrant-client", "crewai", "haystack-ai", "litellm"]',
                encoding="utf-8",
            )
            profile = RepositoryProfiler().profile(root)

            self.assertEqual(
                ["agentscope", "agentuniverse", "anthropic", "autogen", "chromadb",
                 "crewai", "dashscope", "dspy", "elasticsearch", "faiss", "fastmcp",
                 "haystack", "litellm", "llamaindex", "mcp", "milvus", "ollama",
                 "openai", "paddlepaddle", "pytorch", "qdrant", "tensorflow",
                 "transformers", "vllm"],
                profile.frameworks,
            )

    def test_python_framework_names_require_declared_dependencies(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "pyproject.toml").write_text(
                '[project]\ndescription = "Uses MCP and OpenAI someday"\n'
                'dependencies = ["openai-helper", "langchain-core>=0.3"]',
                encoding="utf-8",
            )
            (root / "requirements.txt").write_text(
                '# tensorflow is not installed\nqdrant-client>=1.0\n', encoding="utf-8"
            )

            profile = RepositoryProfiler().profile(root)

            self.assertEqual(["langchain", "qdrant"], profile.frameworks)

    def test_mcp_roles_require_source_imports(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "requirements.txt").write_text("mcp>=1\nfastmcp>=2\n", encoding="utf-8")
            (root / "server.py").write_text(
                "from mcp.server.fastmcp import FastMCP\n", encoding="utf-8"
            )
            (root / "client.py").write_text(
                "from mcp.client.session import ClientSession\n", encoding="utf-8"
            )

            profile = RepositoryProfiler().profile(root)

            self.assertEqual(["fastmcp", "mcp", "mcp-client", "mcp-server"], profile.frameworks)

    def test_poetry_and_optional_python_dependencies(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "pyproject.toml").write_text(
                '[project.optional-dependencies]\nai = ["pydantic-ai>=0.1"]\n'
                '[tool.poetry.dependencies]\npython = ">=3.11"\nsmolagents = "^1"\n'
                '[tool.poetry.group.search.dependencies]\nqdrant-client = "^1"\n',
                encoding="utf-8",
            )

            profile = RepositoryProfiler().profile(root)

            self.assertEqual(["pydantic-ai", "qdrant", "smolagents"], profile.frameworks)


if __name__ == "__main__":
    unittest.main()
