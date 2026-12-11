import unittest
from unittest.mock import AsyncMock

from stellawiki.portal_store import (
    list_repositories, list_tasks, model_call_report, repository_count,
    repository_detail,
)


class PortalStoreTests(unittest.IsolatedAsyncioTestCase):
    async def test_task_list_exposes_scan_timing(self) -> None:
        connection = AsyncMock()
        connection.fetch.return_value = [{
            "id": 9, "started_at": "2026-09-30T01:00:00+00:00",
            "updated_at": "2026-09-30T01:02:05+00:00", "duration_seconds": 125,
            "reuse_stats": {},
        }]

        result = await list_tasks(connection, 20, 40)

        sql, page_size, offset = connection.fetch.await_args.args
        self.assertIn("t.started_at", sql)
        self.assertIn("duration_seconds", sql)
        self.assertEqual((20, 40), (page_size, offset))
        self.assertEqual(125, result[0]["duration_seconds"])
        self.assertEqual({}, result[0]["scan_progress"])

    async def test_repository_detail_groups_published_documents(self) -> None:
        connection = AsyncMock()
        connection.fetchrow.return_value = {
            "id": 2, "name": "demo", "snapshot_id": 7,
            "profile": {"modules": ["service"]},
            "document_kinds": '{"module-summary": 1}',
            "wiki_navigation": '{"version":1,"sections":[]}',
        }
        connection.fetch.side_effect = [[{
            "id": 10, "kind": "module-summary", "stable_key": "module:service",
            "title": "模块 service", "content": "summary", "evidence": [],
            "fact_references": [],
        }], []]
        connection.fetchval.return_value = 1

        result = await repository_detail(connection, 2, "module-summary", 12, 0)

        self.assertEqual("demo", result["name"])
        self.assertEqual(["service"], result["profile"]["modules"])
        self.assertEqual(1, len(result["documents"]))
        self.assertEqual(1, result["documents_total"])
        self.assertEqual({"module-summary": 1, "business-fact": 1}, result["document_kinds"])
        self.assertEqual({"version": 1, "sections": []}, result["wiki_navigation"])
        self.assertEqual([], result["documents"][0]["references"])
        document_sql = connection.fetch.await_args_list[0].args[0]
        self.assertIn("kind = $2", document_sql)
        self.assertIn("LIMIT $3 OFFSET $4", document_sql)

    async def test_repository_detail_lists_business_facts_from_published_snapshot(self) -> None:
        connection = AsyncMock()
        connection.fetchrow.return_value = {
            "id": 2, "name": "demo", "snapshot_id": 7,
            "profile": {}, "document_kinds": "{}", "wiki_navigation": "{}",
        }
        connection.fetchval.return_value = 1
        connection.fetch.side_effect = [[{
            "id": 4, "stable_key": "business:abc", "fact_type": "validation",
            "source_type": "code-constraint", "module": "service",
            "content": "@Min(1) private Integer amount;", "path": "service/Order.java",
            "line_start": 8, "line_end": 8, "process_group": "",
        }], [], []]

        result = await repository_detail(connection, 2, "business-fact", 12, 0)

        self.assertEqual(1, result["documents_total"])
        self.assertEqual("code-constraint", result["documents"][0]["source_type"])
        self.assertEqual("service/Order.java", result["documents"][0]["evidence"][0]["path"])
        self.assertIn("FROM business_facts", connection.fetch.await_args_list[0].args[0])

    async def test_related_navigation_and_aliases_are_scoped_to_published_snapshot(self) -> None:
        connection = AsyncMock()
        connection.fetchrow.return_value = {
            "id": 2, "name": "demo", "snapshot_id": 7, "profile": {},
            "document_kinds": "{}", "wiki_navigation": "{}",
        }
        connection.fetchval.return_value = 1
        connection.fetch.side_effect = [
            [{"id": 4, "stable_key": "business:abc", "fact_type": "enum-value",
              "source_type": "code-declaration", "module": "service",
              "content": 'ORDER_CREATED("订单已创建")', "path": "service/Order.java",
              "line_start": 8, "line_end": 8, "process_group": ""}],
            [{"business_key": "business:abc", "technical_key": "component:Order",
              "relation_kind": "same-file-nearby", "via_fact_key": "business:abc",
              "business_evidence": {"path": "service/Order.java", "line_start": 8},
              "technical_evidence": {"path": "service/Order.java", "line_start": 3},
              "business_document_id": None, "business_document_kind": None,
              "business_document_title": None, "business_fact_id": 4,
              "business_fact_type": "enum-value", "business_fact_path": "service/Order.java",
              "business_fact_line": 8, "technical_document_id": 10,
              "technical_document_kind": "component", "technical_document_title": "Order"}],
            [{"term": "ORDER_CREATED", "alias": "订单已创建", "fact_key": "business:abc",
              "path": "service/Order.java", "line_start": 8}],
        ]
        result = await repository_detail(connection, 2, "business-fact", 12, 0)
        document = result["documents"][0]
        self.assertEqual("component", document["related"][0]["target_kind"])
        self.assertEqual(10, document["related"][0]["target_id"])
        self.assertEqual("订单已创建", document["aliases"][0]["alias"])
        self.assertTrue(all(call.args[1] == 7 for call in connection.fetch.await_args_list[1:]))

    async def test_technical_page_links_back_to_business_fact(self) -> None:
        connection = AsyncMock()
        connection.fetchrow.return_value = {
            "id": 2, "name": "demo", "snapshot_id": 7, "profile": {},
            "document_kinds": "{}", "wiki_navigation": "{}",
        }
        connection.fetchval.return_value = 1
        connection.fetch.side_effect = [
            [{"id": 10, "kind": "component", "stable_key": "component:Order",
              "title": "Order", "content": "DTO", "evidence": [], "fact_references": []}],
            [{"business_key": "business:abc", "technical_key": "component:Order",
              "relation_kind": "same-file-nearby", "via_fact_key": "business:abc",
              "business_evidence": {"path": "service/Order.java", "line_start": 8},
              "technical_evidence": {"path": "service/Order.java", "line_start": 3},
              "business_document_id": None, "business_document_kind": None,
              "business_document_title": None, "business_fact_id": 4,
              "business_fact_type": "enum-value", "business_fact_path": "service/Order.java",
              "business_fact_line": 8, "technical_document_id": 10,
              "technical_document_kind": "component", "technical_document_title": "Order"}],
        ]
        result = await repository_detail(connection, 2, "component", 12, 0)
        self.assertEqual("business-fact", result["documents"][0]["related"][0]["target_kind"])
        self.assertEqual(4, result["documents"][0]["related"][0]["target_id"])

    async def test_fact_deep_link_resolves_its_server_page(self) -> None:
        connection = AsyncMock()
        connection.fetchrow.side_effect = [
            {"id": 2, "name": "demo", "snapshot_id": 7, "profile": {},
             "document_kinds": "{}", "wiki_navigation": "{}"},
            {"path": "service/Order.java", "line_start": 22, "id": 22},
        ]
        connection.fetchval.side_effect = [13, 30, 30]
        connection.fetch.side_effect = [
            [{"id": 22, "stable_key": "business:target", "fact_type": "validation",
              "source_type": "code-constraint", "module": "service", "content": "@Min(1)",
              "path": "service/Order.java", "line_start": 22, "line_end": 22,
              "process_group": ""}],
            [], [],
        ]
        result = await repository_detail(connection, 2, "business-fact", 12, 0, 22)
        self.assertEqual(2, result["documents_page"])
        self.assertEqual(22, result["documents"][0]["id"])
        self.assertEqual(12, connection.fetch.await_args_list[0].args[-1])

    async def test_wiki_stable_key_resolves_page_after_first_twelve(self) -> None:
        connection = AsyncMock()
        connection.fetchrow.side_effect = [
            {"id": 2, "name": "demo", "snapshot_id": 7, "profile": {},
             "document_kinds": "{}", "wiki_navigation": "{}"},
            {"stable_key": "wiki:module-abc:function-xyz"},
        ]
        connection.fetchval.side_effect = [14, 20, 0]
        connection.fetch.side_effect = [[{
            "id": 19, "kind": "wiki-page", "stable_key": "wiki:module-abc:function-xyz",
            "title": "功能", "content": "## 功能介绍", "evidence": [],
            "fact_references": [],
        }], []]
        result = await repository_detail(
            connection, 2, "wiki-page", 12, 0,
            requested_stable_key="wiki:module-abc:function-xyz",
        )
        self.assertEqual(2, result["documents_page"])
        self.assertEqual("wiki:module-abc:function-xyz", result["documents"][0]["stable_key"])

    async def test_repository_list_searches_alias_and_ssh_path(self) -> None:
        connection = AsyncMock()
        connection.fetch.return_value = []
        connection.fetchval.return_value = 1

        await list_repositories(connection, 20, 0, "project-service")
        total = await repository_count(connection, "project-service")

        sql, page_size, offset, query = connection.fetch.await_args.args
        self.assertIn("r.ssh_url ILIKE", sql)
        self.assertIn("t.updated_at DESC NULLS LAST", sql)
        self.assertEqual((20, 0, "project-service"), (page_size, offset, query))
        self.assertEqual("project-service", connection.fetchval.await_args.args[-1])
        self.assertEqual(1, total)

    async def test_model_call_report_returns_totals_groups_and_recent(self) -> None:
        connection = AsyncMock()
        connection.fetchrow.return_value = {"calls": 4, "failed": 1}
        connection.fetch.side_effect = [
            [{"phase": "module-summary", "calls": 3}],
            [{"id": 4, "phase": "search-embedding"}],
        ]

        report = await model_call_report(connection, 20, 20)

        self.assertEqual(4, report["totals"]["calls"])
        self.assertEqual("module-summary", report["groups"][0]["phase"])
        self.assertEqual(4, report["recent"][0]["id"])
        self.assertEqual((20, 20), connection.fetch.await_args_list[1].args[-2:])
