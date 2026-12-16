import json
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from stellawiki.business_facts import BusinessFact
from stellawiki.business_wiki import _page_references, build_business_wiki
from stellawiki.knowledge import KnowledgeDocument
from stellawiki.model_client import SummaryTruncatedError


class BusinessWikiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.facts = [BusinessFact(
            "business:order", "document-statement", "project-document", "src",
            "客户提交订单后进入待审核状态", "README.md", 10, 10,
        )]
        self.sources = [KnowledgeDocument(
            "http-endpoint", "endpoint:create", "POST /orders",
            "处理方法=createOrder", [{"path": "src/Order.py", "line_start": 20}],
        )]

    async def test_process_citations_are_scoped_to_the_original_document(self):
        self.sources[0].kind = "business-process"
        self.sources[0].content = "审核通过 [F99]"
        pages = await build_business_wiki("demo", [], self.sources, None, use_model=False)
        self.assertNotIn("[F99]", pages[1].content)
        self.assertIn("[F1]", pages[1].content)
        self.assertEqual([1], [ref["number"] for ref in pages[1].references])

    async def test_fallback_keeps_multiline_evidence_inside_one_list_item(self):
        self.sources[0].content = "处理方法=createOrder\n\n### 请求\n```java\nsubmit();\n```"
        pages = await build_business_wiki("demo", [], self.sources, None, use_model=False)
        self.assertTrue(pages)
        self.assertTrue(any("submit();" in page.content for page in pages))
        self.assertTrue(all("\n### 请求" not in page.content for page in pages))

    async def test_business_modules_and_functions_have_individual_pages(self):
        client = MagicMock()
        client.summarize = AsyncMock(side_effect=[
            json.dumps({"modules": [{"title": "订单管理", "evidence": [1],
                                    "functions": [{"title": "提交订单", "evidence": [1, 2]}]}]}),
            "## 代码库定位\n系统包含订单处理。[F1]\n## 业务模块\n订单管理。[F1]",
            "## 模块介绍\n处理订单。[F1]\n## 功能列表\n提交订单。[F1]",
            "## 功能介绍\n客户提交订单。[F1]\n## 触发条件\n接口接收请求。[F2]\n## 实现依据\n源码：README.md:10。[F1]",
        ])
        documents = await build_business_wiki("demo", self.facts, self.sources, client)
        plan = json.loads(documents[0].content)
        self.assertEqual("总览", plan["sections"][0]["title"])
        self.assertEqual("订单管理", plan["sections"][1]["title"])
        self.assertEqual(["模块介绍", "提交订单"],
                         [page["title"] for page in plan["sections"][1]["pages"]])
        self.assertEqual(3, len([item for item in documents if item.kind == "wiki-page"]))
        self.assertTrue(documents[-1].references)
        self.assertIn("代码位置：README.md:10", documents[-1].content)

    async def test_bad_page_falls_back_without_blocking_following_pages(self):
        client = MagicMock()
        client.summarize = AsyncMock(side_effect=[
            json.dumps({"modules": [{"title": "订单管理", "evidence": [1],
                                    "functions": [{"title": "提交订单", "evidence": [1]}]}]}),
            "## 代码库定位\n无证据的结论。[F99]",
            "## 模块介绍\n订单处理。[F1]\n## 功能列表\n提交订单。[F1]",
            "## 功能介绍\n订单提交。[F1]\n## 实现依据\n源码：README.md:10。[F1]",
        ])
        stats = {}
        documents = await build_business_wiki("demo", self.facts, self.sources,
                                              client, stats=stats)
        self.assertEqual(3, len([item for item in documents if item.kind == "wiki-page"]))
        self.assertEqual(1, len(stats["business_wiki_page_failures"]))
        self.assertNotIn("F99", documents[1].content)
        self.assertTrue(documents[1].content.startswith("## 代码库定位"))
        self.assertIn("## 业务模块", documents[1].content)
        retry = MagicMock()
        retry.summarize = AsyncMock(return_value="## 代码库定位\n订单系统。[F1]\n## 业务模块\n订单管理。[F1]")
        stats = {}
        result = await build_business_wiki(
            "demo", self.facts, self.sources, retry, stats=stats,
            cache={doc.stable_key: doc for doc in documents})
        retry.summarize.assert_awaited_once()
        self.assertIn("本页上次回退", retry.summarize.await_args.args[0])
        self.assertEqual("wiki-page", retry.summarize.await_args.kwargs["phase"])
        self.assertTrue(stats["reused_business_plan"])
        self.assertEqual(["model", "reused", "reused"], list(stats["wiki_page_sources"].values()))
        self.assertIn("订单系统", result[1].content)

    async def test_invalid_plan_keeps_overview_and_no_fake_modules(self):
        client = MagicMock()
        client.summarize = AsyncMock(side_effect=[
            "invalid", RuntimeError("offline"), RuntimeError("offline"),
        ])
        stats = {}
        documents = await build_business_wiki("demo", self.facts, self.sources,
                                              client, stats=stats)
        self.assertEqual(1, len(json.loads(documents[0].content)["sections"]))
        self.assertEqual(1, len([item for item in documents if item.kind == "wiki-page"]))
        self.assertIn("[F1]", documents[1].content)

    async def test_page_limit_never_publishes_unreachable_directory_entries(self):
        client = MagicMock()
        client.summarize = AsyncMock(side_effect=[
            json.dumps({"modules": [{"title": "订单管理", "evidence": [1],
                                    "functions": [{"title": "提交订单", "evidence": [1]}]}]}),
            "## 代码库定位\n订单处理。[F1]",
        ])
        with patch.dict("os.environ", {"BUSINESS_WIKI_PAGE_LIMIT": "1"}):
            documents = await build_business_wiki("demo", self.facts, self.sources, client)
        plan = json.loads(documents[0].content)
        self.assertEqual(1, len(plan["sections"]))
        self.assertEqual(1, len([item for item in documents if item.kind == "wiki-page"]))

    async def test_truncated_page_retries_before_source_fallback(self):
        client = MagicMock()
        client.summarize = AsyncMock(side_effect=[
            json.dumps({"modules": [{"title": "订单管理", "evidence": [1],
                                    "functions": []}]}),
            SummaryTruncatedError("length"),
            "## 代码库定位\n订单处理。[F1]\n## 业务模块\n订单管理。[F1]",
            "## 模块介绍\n订单处理。[F1]",
        ])
        stats = {}
        documents = await build_business_wiki("demo", self.facts, self.sources,
                                              client, stats=stats)
        self.assertEqual(["wiki:overview:project-overview"],
                         stats["business_wiki_short_retries"])
        self.assertEqual([], stats["business_wiki_page_failures"])
        self.assertEqual(3, len(documents))

    def test_wrapped_paragraph_is_cited_but_uncited_paragraph_is_rejected(self):
        records = [{"key": "business:order", "kind": "document-statement",
                    "text": "订单说明", "evidence": [{"path": "README.md", "line_start": 1}]}]
        self.assertEqual(1, len(_page_references(
            "## 代码库定位\n订单处理分为两步，\n由客户提交。[F1]", records, [1], "overview",
        )))
        with self.assertRaises(ValueError):
            _page_references("## 代码库定位\n订单处理。[F1]\n\n没有依据的能力。", records, [1], "overview")

    def test_template_rejects_wrong_heading_order_and_empty_sections(self):
        records = [{"key": "business:order", "kind": "document-statement",
                    "text": "订单说明", "evidence": [{"path": "README.md", "line_start": 1}]}]
        invalid_pages = [
            "## 项目定位\n订单处理。[F1]",
            "## 核心能力\n处理订单。[F1]\n## 代码库定位\n订单处理。[F1]",
            "## 代码库定位\n订单处理。[F1]\n## 核心能力",
        ]
        for content in invalid_pages:
            with self.subTest(content=content), self.assertRaises(ValueError):
                _page_references(content, records, [1], "overview")

    def test_function_logic_requires_sequential_numbered_steps(self):
        records = [{"key": "business:order", "kind": "process-step",
                    "text": "1. 接收订单", "evidence": [{"path": "README.md", "line_start": 1}]}]
        valid = ("## 功能介绍\n提交订单。[F1]\n## 业务逻辑\n"
                 "1. 接收订单。[F1]\n2. 返回结果。[F1]\n"
                 "## 实现依据\n源码：README.md:1。[F1]")
        self.assertEqual(1, len(_page_references(valid, records, [1], "function")))
        with self.assertRaises(ValueError):
            _page_references(valid.replace("2. 返回", "3. 返回"), records, [1], "function")
