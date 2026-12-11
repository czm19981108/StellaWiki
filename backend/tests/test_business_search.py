import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from stellawiki.business_facts import BusinessFact
from stellawiki.business_links import BusinessAlias, BusinessTechnicalLink
from stellawiki.knowledge import KnowledgeDocument
from stellawiki.scan_store import keyword_search, semantic_search, publish_and_finish_task
from stellawiki.main import search_knowledge


class BusinessSearchTests(unittest.IsolatedAsyncioTestCase):
    async def test_business_fact_filter_and_alias_search_keep_real_source_id(self):
        connection = AsyncMock()
        connection.fetch.return_value = [{
            "id": -4, "source_id": 4, "stable_key": "business:abc",
            "kind": "business-fact", "title": "enum", "content": "ORDER_CREATED",
            "evidence": '[{"path":"Order.java","line_start":8}]', "score": 0.9,
        }]
        rows = await keyword_search(connection, "订单已创建", 2, 10,
                                    "business-fact", "enum-value", "service")
        self.assertEqual(-4, rows[0]["id"])
        self.assertEqual(4, rows[0]["source_id"])
        self.assertEqual("Order.java", rows[0]["evidence"][0]["path"])
        sql, query, repository, limit, fact_type, module = connection.fetch.await_args.args
        self.assertIn("business_aliases", sql)
        self.assertEqual(("订单已创建", 2, 10, "enum-value", "service"),
                         (query, repository, limit, fact_type, module))

    async def test_document_filters_cover_fact_references_and_linked_technical_items(self):
        connection = AsyncMock()
        connection.fetch.return_value = []
        await keyword_search(connection, "客单", 2, 10,
                             "business-rules", "validation", "service")
        sql, *params = connection.fetch.await_args.args
        self.assertIn("jsonb_array_elements(d.fact_references)", sql)
        self.assertIn("business_technical_links", sql)
        self.assertIn("business_aliases", sql)
        self.assertEqual(["客单", 2, 10, "business-rules", "validation", "service"], params)

    async def test_semantic_filters_exclude_null_vectors(self):
        connection = AsyncMock()
        connection.fetch.return_value = []
        await semantic_search(connection, [0.1, 0.2], 2, 10,
                              "business-rules", "validation", "service")
        sql, *params = connection.fetch.await_args.args
        self.assertIn("d.embedding IS NOT NULL", sql)
        self.assertEqual(["[0.1,0.2]", 2, 10, "business-rules", "validation", "service"], params)

    async def test_api_forwards_all_filters_and_skips_embedding_for_raw_facts(self):
        database = MagicMock()
        database.close = AsyncMock()
        keyword = AsyncMock(return_value=[{
            "id": -4, "source_id": 4, "kind": "business-fact",
            "title": "订单", "content": "订单已创建", "score": 0.8,
        }])
        with patch("stellawiki.main.connect_postgres", new=AsyncMock(return_value=database)), \
             patch("stellawiki.main.keyword_search", new=keyword), \
             patch("stellawiki.main.ModelClient.from_env") as model:
            result = await search_knowledge(
                "客单", "hybrid", 2, 10, "business-fact", "enum-value", "service",
            )
        self.assertEqual((database, "客单", 2, 30, "business-fact", "enum-value", "service"),
                         keyword.await_args.args)
        self.assertEqual("unavailable", result["semantic_status"])
        self.assertEqual(4, result["results"][0]["source_id"])
        model.assert_not_called()

    async def test_links_and_aliases_publish_in_same_transaction(self):
        connection = MagicMock()
        connection.transaction.return_value = AsyncMock()
        connection.fetchval = AsyncMock(side_effect=[17, 1, 1, 1, 1])
        connection.executemany = AsyncMock()
        connection.execute = AsyncMock(return_value="UPDATE 1")
        fact = BusinessFact("business:abc", "enum-value", "code-declaration", "service",
                            'ORDER_CREATED("订单已创建")', "Order.java", 8, 8)
        link = BusinessTechnicalLink("business:abc", "component:Order",
                                     "same-file-nearby", "business:abc",
                                     {"path": "Order.java", "line_start": 8},
                                     {"path": "Order.java", "line_start": 3})
        alias = BusinessAlias("ORDER_CREATED", "订单已创建", "business:abc", "Order.java", 8)
        document = KnowledgeDocument("component", "component:Order", "Order", "DTO",
                                     embedding=[0.1, 0.2, 0.3])
        with patch("stellawiki.cross_repository.refresh_cross_repository_calls",
                   new=AsyncMock(return_value={})):
            await publish_and_finish_task(
                connection, 3, 1, 2, "main", "a" * 40, {}, [document],
                "b" * 64, "p", "chat", "embedding", 3,
                business_facts=[fact], business_links=[link], business_aliases=[alias],
            )
        statements = [call.args[0] for call in connection.executemany.await_args_list]
        self.assertEqual(4, len(statements))
        self.assertTrue(any("INSERT INTO business_technical_links" in sql for sql in statements))
        self.assertTrue(any("INSERT INTO business_aliases" in sql for sql in statements))
        connection.transaction.return_value.__aexit__.assert_awaited_once()

    async def test_publication_rejects_dangling_business_link_before_transaction(self):
        connection = MagicMock()
        document = KnowledgeDocument("component", "component:Order", "Order", "DTO",
                                     embedding=[0.1, 0.2, 0.3])
        link = BusinessTechnicalLink("business:missing", "component:Order",
                                     "same-file-nearby", "business:missing", {}, {})
        with self.assertRaisesRegex(ValueError, "business link target"):
            await publish_and_finish_task(
                connection, 3, 1, 2, "main", "a" * 40, {}, [document],
                "b" * 64, "p", "chat", "embedding", 3,
                business_links=[link],
            )
        connection.transaction.assert_not_called()
