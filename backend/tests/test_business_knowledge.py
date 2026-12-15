import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from stellawiki.business_facts import BusinessFact
from stellawiki.business_knowledge import BUSINESS_KNOWLEDGE_VERSION, build_business_documents
from stellawiki.business_links import BUSINESS_LINK_VERSION
from stellawiki.business_process import BUSINESS_PROCESS_VERSION
from stellawiki.business_facts import BUSINESS_FACT_VERSION
from stellawiki.knowledge import KnowledgeDocument
from stellawiki.scan_store import publish_and_finish_task, find_unchanged_snapshot
from stellawiki.main import search_knowledge


FACTS = [
    BusinessFact("business:rule", "validation", "code-constraint", "service",
                 "@Min(1) private Integer amount;", "service/Order.java", 3, 4),
    BusinessFact("business:field", "model-field", "code-declaration", "service",
                 "private Integer amount;", "service/Order.java", 5, 5),
]


class BusinessKnowledgeTests(unittest.IsolatedAsyncioTestCase):
    async def test_markdown_bullet_variants_still_require_valid_citations(self):
        client = MagicMock()
        client.summarize = AsyncMock(side_effect=["## 规则\n* 金额最小值 1。[F1]",
                                                  "## 字段\n+ 金额字段。[F99]"])
        docs, degraded = await build_business_documents(FACTS, client)
        self.assertTrue(degraded)
        self.assertIn("- 金额最小值", docs[0].content)
        self.assertNotIn("[F99]", docs[1].content)

    async def test_generated_rule_keeps_resolvable_source_reference(self):
        client = MagicMock()
        client.summarize = AsyncMock(side_effect=["## 显式规则与约束\n- 金额字段标注最小值 1。[F1]",
                                                  "## 领域模型与数据字典\n- 模型声明 amount 字段。[F1]"])
        documents, degraded = await build_business_documents(FACTS, client)
        self.assertFalse(degraded)
        self.assertEqual(["business-rules", "business-dictionary"],
                         [document.kind for document in documents])
        self.assertEqual("business:rule", documents[0].references[0]["stable_key"])
        self.assertEqual("service/Order.java", documents[0].evidence[0]["path"])

    async def test_business_page_uses_configured_output_limit(self):
        client = MagicMock()
        client.summarize = AsyncMock(return_value="## 显式规则与约束\n- 金额下限。[F1]")
        with patch.dict("os.environ", {"BUSINESS_PAGE_MAX_TOKENS": "14400"}):
            await build_business_documents(FACTS[:1], client)
        self.assertEqual(14400, client.summarize.await_args.kwargs["max_tokens"])

    async def test_chat_failure_uses_literal_facts(self):
        client = MagicMock()
        client.summarize = AsyncMock(side_effect=RuntimeError("gateway unavailable"))
        documents, degraded = await build_business_documents(FACTS, client)
        self.assertTrue(degraded)
        self.assertIn("@Min(1) private Integer amount; [F1]", documents[0].content)
        self.assertEqual("business:rule", documents[0].references[0]["stable_key"])
        self.assertEqual(2, client.summarize.await_count)

    async def test_more_than_32_facts_have_detail_pages_and_coverage(self):
        facts = [BusinessFact(f"business:{index}", "document-statement", "project-document",
                              "service", f"订单状态说明 {index}", f"service/doc{index}.md", 1, 1)
                 for index in range(70)]
        client = MagicMock()
        client.summarize = AsyncMock(side_effect=RuntimeError("gateway unavailable"))
        stats = {}
        documents, degraded = await build_business_documents(facts, client, stats=stats)
        overview = [document for document in documents if document.kind == "business-overview"]
        self.assertTrue(degraded)
        self.assertEqual(3, len(overview))
        self.assertEqual(70, len({reference["stable_key"] for document in overview
                                  for reference in document.references}))
        self.assertEqual({"eligible": 70, "included": 70, "model_input": 70, "cited": 70,
                          "pages": 3, "source_only_pages": 3, "not_included": 0},
                         stats["business_coverage"]["business-overview"])

    async def test_one_failed_business_page_does_not_skip_the_next(self):
        client = MagicMock()
        client.summarize = AsyncMock(side_effect=[RuntimeError("gateway unavailable"),
                                                  "## 领域模型与数据字典\n- 字段声明。[F1]"])
        stats = {}
        documents, degraded = await build_business_documents(FACTS, client, stats=stats)
        self.assertTrue(degraded)
        self.assertEqual(2, client.summarize.await_count)
        self.assertIn("business-rules", stats["business_page_failures"])
        self.assertEqual("## 领域模型与数据字典\n- 字段声明。[F1]", documents[1].content)

    async def test_duplicate_literal_keeps_both_source_locations(self):
        facts = [BusinessFact(f"business:{index}", "document-statement",
                              "project-document", "order", "订单状态说明",
                              f"order/doc{index}.md", 1, 1) for index in range(2)]
        client = MagicMock()
        client.summarize = AsyncMock(side_effect=RuntimeError("gateway unavailable"))
        stats = {}
        documents, _ = await build_business_documents(facts, client, stats=stats)
        overview = next(document for document in documents if document.kind == "business-overview")
        self.assertEqual(1, len(overview.references))
        self.assertEqual(2, len(overview.references[0]["evidence"]))
        self.assertEqual(1, stats["business_coverage"]["business-overview"]["not_included"])

    async def test_detail_model_budget_keeps_remaining_source_pages(self):
        facts = [BusinessFact(f"business:{index}", "document-statement", "project-document",
                              "order", f"订单状态 {index}", f"order/{index}.md", 1, 1)
                 for index in range(70)]
        client = MagicMock()
        client.summarize = AsyncMock(return_value="## 业务知识\n- 源码声明。[F1]")
        stats = {}
        with patch.dict("os.environ", {"BUSINESS_MODEL_DETAIL_PAGE_LIMIT": "1"}):
            documents, degraded = await build_business_documents(facts, client, stats=stats)
        self.assertFalse(degraded)
        self.assertEqual(4, client.summarize.await_count)
        self.assertEqual(70, stats["business_coverage"]["business-overview"]["included"])
        self.assertEqual(64, stats["business_coverage"]["business-overview"]["model_input"])
        self.assertEqual(1, stats["business_coverage"]["business-overview"]["source_only_pages"])
        self.assertEqual(3, len([item for item in documents
                                 if item.kind == "business-overview"]))

        retry_client = MagicMock()
        retry_client.summarize = AsyncMock(return_value="## 业务知识\n- 源码声明。[F1]")
        with patch.dict("os.environ", {"BUSINESS_MODEL_DETAIL_PAGE_LIMIT": "2"}):
            second, second_degraded = await build_business_documents(
                facts, retry_client, cache={item.stable_key: item for item in documents})
        self.assertFalse(second_degraded)
        self.assertEqual(2, retry_client.summarize.await_count)
        self.assertEqual(6, len(second))

    async def test_existing_chat_failure_skips_business_model_calls(self):
        client = MagicMock()
        client.summarize = AsyncMock()
        documents, degraded = await build_business_documents(FACTS, client, use_model=False)
        self.assertTrue(degraded)
        self.assertEqual(2, len(documents))
        client.summarize.assert_not_awaited()

    async def test_bad_model_citation_falls_back(self):
        client = MagicMock()
        client.summarize = AsyncMock(return_value="## 规则\n- 未证实的结论。[F99]")
        stats = {}
        documents, degraded = await build_business_documents(FACTS, client, stats=stats)
        self.assertTrue(degraded)
        self.assertNotIn("F99", documents[0].content)
        self.assertEqual(["unknown-fact-reference"],
                         stats["business_validation_failures"]["business-rules"])

    async def test_long_valid_summary_is_not_rejected_by_character_count(self):
        client = MagicMock()
        client.summarize = AsyncMock(return_value="## 显式规则与约束\n- " + "金额规则" * 500 + " [F1]")
        stats = {}
        documents, degraded = await build_business_documents(FACTS[:1], client, stats=stats)
        self.assertFalse(degraded)
        self.assertGreater(len(documents[0].content), 1800)
        self.assertEqual("business:rule", documents[0].references[0]["stable_key"])
        self.assertEqual({}, stats["business_validation_failures"])

    async def test_format_failures_are_recorded_without_model_output(self):
        client = MagicMock()
        client.summarize = AsyncMock(return_value="## 显式规则与约束\n解释\n- 金额规则。")
        stats = {}
        documents, degraded = await build_business_documents(FACTS[:1], client, stats=stats)
        self.assertTrue(degraded)
        self.assertEqual(["invalid-line-format", "missing-fact-reference"],
                         stats["business_validation_failures"]["business-rules"])
        self.assertNotIn("解释", documents[0].content)
        self.assertEqual(1, client.summarize.await_count)

    async def test_degraded_snapshot_allows_missing_embedding_atomically(self):
        connection = MagicMock()
        connection.transaction.return_value = AsyncMock()
        connection.fetchval = AsyncMock(side_effect=[17, 1])
        connection.executemany = AsyncMock()
        connection.execute = AsyncMock(return_value="UPDATE 1")
        document = KnowledgeDocument("business-rules", "business-rules", "规则", "原文")
        with patch("stellawiki.cross_repository.refresh_cross_repository_calls",
                   new=AsyncMock(return_value={})):
            await publish_and_finish_task(
                connection, 3, 1, 2, "main", "a" * 40, {}, [document],
                "b" * 64, "v", "chat", "embedding", 3,
                business_generation_status="degraded",
            )
        self.assertIsNone(connection.executemany.await_args.args[1][0][7])
        connection.transaction.return_value.__aexit__.assert_awaited_once()

    async def test_old_snapshot_does_not_satisfy_stage_two_reuse(self):
        connection = MagicMock()
        connection.fetchrow = AsyncMock(return_value=None)
        await find_unchanged_snapshot(connection, 1, "a" * 40, "p", "c", "e", 3)
        sql, *params = connection.fetchrow.await_args.args
        self.assertIn("business_knowledge_version", sql)
        self.assertIn("degraded_reasons", sql)
        self.assertEqual((BUSINESS_KNOWLEDGE_VERSION, BUSINESS_LINK_VERSION,
                          BUSINESS_PROCESS_VERSION, BUSINESS_FACT_VERSION),
                         tuple(params[-4:]))

    async def test_hybrid_search_falls_back_to_keywords_on_embedding_failure(self):
        database = MagicMock()
        database.close = AsyncMock()
        row = {"id": 1, "title": "显式规则", "content": "金额下限", "score": 0.9}
        with patch("stellawiki.main.connect_postgres", new=AsyncMock(return_value=database)), \
             patch("stellawiki.main.keyword_search", new=AsyncMock(return_value=[row])), \
             patch("stellawiki.main.has_missing_embeddings", new=AsyncMock(return_value=False)), \
             patch("stellawiki.main.ModelClient.from_env", side_effect=RuntimeError("offline")):
            result = await search_knowledge("金额", "hybrid", None, 10)
        self.assertEqual("unavailable", result["semantic_status"])
        self.assertEqual(1, result["count"])
        database.close.assert_awaited_once()

    async def test_hybrid_search_reports_unindexed_snapshot_without_model_call(self):
        database = MagicMock()
        database.close = AsyncMock()
        with patch("stellawiki.main.connect_postgres", new=AsyncMock(return_value=database)), \
             patch("stellawiki.main.keyword_search", new=AsyncMock(return_value=[])), \
             patch("stellawiki.main.has_missing_embeddings", new=AsyncMock(return_value=True)), \
             patch("stellawiki.main.ModelClient.from_env") as model:
            result = await search_knowledge("规则", "hybrid", 2, 10)
        self.assertEqual("unavailable", result["semantic_status"])
        model.assert_not_called()
