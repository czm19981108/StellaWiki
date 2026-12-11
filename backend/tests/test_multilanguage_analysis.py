import json
import tempfile
import unittest
from pathlib import Path

from stellawiki.analyzers import RepositoryProfiler
from stellawiki.knowledge import KnowledgeBuilder


class MultilanguageAnalysisTests(unittest.TestCase):
    def test_redis_message_facts_need_explicit_operation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "queue.py").write_text(
                "queue = get_redis_queue()\n"
                "queue.rpush('pending', payload)\n"
                "queue.blpop('pending')\n", encoding="utf-8",
            )
            analysis = RepositoryProfiler().profile(root).to_dict()["code_analysis"]
            self.assertEqual(
                {("producer", "pending"), ("consumer", "pending")},
                {(item["direction"], item["destination"]) for item in analysis["message_endpoints"]},
            )

    def test_python_vue_react_facts_and_unanalyzed_language(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            backend = root / "backend"
            frontend = root / "frontend"
            react = root / "react"
            for path in (backend, frontend / "src" / "views", frontend / "src" / "router", react / "src"):
                path.mkdir(parents=True)
            (backend / "requirements.txt").write_text("fastapi\n", encoding="utf-8")
            (backend / "main.py").write_text(
                'import db_service\nfrom fastapi import FastAPI\napp = FastAPI()\n'
                '@app.get("/api/issues/{issue_id}")\n'
                'def get_issue(issue_id: str):\n'
                '    return db_service.get_issue(issue_id)\n', encoding="utf-8",
            )
            (backend / "db_service.py").write_text(
                'def get_issue(issue_id):\n'
                '    cursor.execute("SELECT * FROM documents WHERE issue_id = %s", (issue_id,))\n',
                encoding="utf-8",
            )
            (backend / "worker.py").write_text(
                "redis_queue = get_redis_queue()\n"
                "process = ctx.Process(target=start_worker)\n",
                encoding="utf-8",
            )
            (frontend / "package.json").write_text(json.dumps({"dependencies": {"vue": "3", "axios": "1"}}), encoding="utf-8")
            (frontend / "src" / "views" / "DetailView.vue").write_text(
                '<template><div>detail</div></template>\n', encoding="utf-8",
            )
            (frontend / "src" / "router" / "index.js").write_text(
                "const routes = [{ path: '/detail/:docId', component: DetailView }]\n",
                encoding="utf-8",
            )
            (frontend / "src" / "api.js").write_text(
                "export const getDetail = id => api.get(`/api/documents/${id}/detail`)\n"
                "export const getIssue = id => api.get(`/api/issues/${id}`)\n",
                encoding="utf-8",
            )
            (react / "package.json").write_text(json.dumps({"dependencies": {"react": "18"}}), encoding="utf-8")
            (react / "src" / "index.jsx").write_text(
                'class Dashboard extends Component { render() { return <div/> } }\n'
                '<Route path="/workspace" component={Dashboard} />\n'
                'const Settings = () => <section/>\n'
                '<Route path="/settings" element={<Settings/>} />\n'
                'fetch(`${iCafeRoot}space/${id}`)\n', encoding="utf-8",
            )
            (root / "other.go").write_text("package main\n", encoding="utf-8")

            profile = RepositoryProfiler().profile(root).to_dict()
            analysis = profile["code_analysis"]
            self.assertEqual(["backend", "frontend", "react"], profile["modules"])
            self.assertEqual("not_analyzed", profile["analysis_coverage"]["go"]["status"])
            self.assertEqual(1, profile["languages"]["vue"]["files"])
            self.assertTrue(any(item["path"] == "/api/issues/{issue_id}" for item in analysis["endpoints"]))
            self.assertTrue(any(item["tables"] == ["documents"] for item in analysis["sql_statements"]))
            self.assertTrue(any(item["target"].endswith("db_service.get_issue") for item in analysis["relations"]))
            self.assertTrue(any(item["kind"] == "vue-component" for item in analysis["components"]))
            self.assertTrue(any(item["kind"] == "react-component" for item in analysis["components"]))
            self.assertEqual({"/detail/:docId", "/workspace", "/settings"},
                             {item["path"] for item in analysis["page_routes"]})
            self.assertTrue(any(item["path"] == "/api/documents/{dynamic}/detail" for item in analysis["remote_calls"]))
            self.assertTrue(any(item["kind"] == "frontend-http" and item["target"].endswith("main.get_issue")
                                for item in analysis["relations"]))
            self.assertEqual([], analysis["message_endpoints"])

            builder = KnowledgeBuilder.__new__(KnowledgeBuilder)
            documents = builder._fact_documents(profile)
            self.assertTrue(any(item.kind == "page-route" for item in documents))
            self.assertTrue(any(item.kind == "http-endpoint" for item in documents))
            self.assertTrue(any(item.kind == "sql" for item in documents))
            self.assertTrue(any(item.kind == "analysis-coverage" and "未分析" in item.title
                                for item in documents))


if __name__ == "__main__":
    unittest.main()
