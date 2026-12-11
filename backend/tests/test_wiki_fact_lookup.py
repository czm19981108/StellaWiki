import importlib.util
import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "m9" / "resolve-wiki-f1.py"
SPEC = importlib.util.spec_from_file_location("resolve_wiki_f1", SCRIPT)
assert SPEC and SPEC.loader
lookup = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(lookup)


class WikiFactLookupTests(unittest.TestCase):
    def test_f1_uses_first_planned_kind_and_relevance_order(self) -> None:
        def fake_fetch(_api: str, _repository_id: int, **params: object) -> dict:
            if params["kind"] == "wiki-page":
                return {"wiki_navigation": {"sections": [{
                    "id": "overview", "pages": [{
                        "id": "project-map", "title": "仓库总体概况",
                        "objective": "说明模块边界", "document_kinds": ["module-summary", "component"],
                    }],
                }]}}
            if params["page"] == 1:
                return {"total_pages": 2, "documents": [{
                    "kind": "module-summary", "stable_key": "module:unrelated",
                    "title": "其他模块", "content": "无关内容", "evidence": [],
                }]}
            return {"total_pages": 2, "documents": [{
                "kind": "module-summary", "stable_key": "module:main",
                "title": "核心模块", "content": "模块边界清晰",
                "evidence": [{"path": "src/Main.java", "line_start": 12, "line_end": 14}],
            }]}

        output = io.StringIO()
        with patch.object(lookup, "fetch", side_effect=fake_fetch), patch.object(
            sys, "argv", [str(SCRIPT), "http://api/api/v1",
                          "http://portal/repositories/8/wiki/overview/project-map"]
        ), redirect_stdout(output):
            lookup.main()

        self.assertIn("[F1] 核心模块", output.getvalue())
        self.assertIn("src/Main.java:12-14", output.getvalue())


if __name__ == "__main__":
    unittest.main()
