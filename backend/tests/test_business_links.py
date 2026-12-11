import unittest
from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock

from stellawiki.business_facts import BusinessFact
from stellawiki.business_knowledge import build_business_documents
from stellawiki.business_links import build_business_technical_links, extract_explicit_aliases
from stellawiki.knowledge import KnowledgeDocument


class BusinessLinkTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.fact = BusinessFact(
            "business:order", "model-field", "code-declaration", "service",
            "private Integer orderAmount;", "service/OrderDTO.java", 20, 20,
        )

    def test_nearby_source_generates_bidirectional_link_rows_without_guessing_calls(self):
        technical = KnowledgeDocument(
            "component", "component:OrderDTO", "OrderDTO", "DTO",
            evidence=[{"path": "service/OrderDTO.java", "line_start": 4, "line_end": 4}],
        )
        remote = KnowledgeDocument(
            "component", "component:Unrelated", "Unrelated", "DTO",
            evidence=[{"path": "other/Unrelated.java", "line_start": 20}],
        )
        page = KnowledgeDocument(
            "business-dictionary", "business-dictionary", "字典", "字段 [F1]",
            references=[{"number": 1, "stable_key": self.fact.stable_key}],
        )
        links = build_business_technical_links([self.fact], [technical, remote, page])
        self.assertEqual(2, len(links))
        self.assertEqual({"business:order", "business-dictionary"},
                         {link.business_key for link in links})
        self.assertEqual({"component:OrderDTO"}, {link.technical_key for link in links})
        self.assertEqual({"same-file-nearby", "cites-linked-fact"},
                         {link.relation_kind for link in links})
        self.assertEqual({"service/OrderDTO.java"},
                         {link.technical_evidence["path"] for link in links})

    def test_distant_same_file_is_not_linked(self):
        technical = KnowledgeDocument(
            "component", "component:Other", "Other", "",
            evidence=[{"path": self.fact.path, "line_start": 120}],
        )
        self.assertEqual([], build_business_technical_links([self.fact], [technical]))

    def test_aliases_require_explicit_source_text(self):
        explicit = replace(self.fact, stable_key="business:alias",
                           content="客户订单（简称客单）")
        enum = replace(self.fact, stable_key="business:enum", fact_type="enum-value",
                       content='ORDER_CREATED("订单已创建"),')
        aliases = extract_explicit_aliases([explicit, enum, self.fact])
        self.assertEqual({("客户订单", "客单"), ("ORDER_CREATED", "订单已创建")},
                         {(alias.term, alias.alias) for alias in aliases})
        self.assertEqual({"business:alias", "business:enum"},
                         {alias.fact_key for alias in aliases})

    async def test_unchanged_page_skips_chat_and_refreshes_moved_source_line(self):
        fact = replace(self.fact, fact_type="explicit-comment")
        client = MagicMock()
        client.summarize = AsyncMock(return_value="## 业务概述\n- 声明订单金额字段。[F1]")
        first, degraded = await build_business_documents([fact], client)
        self.assertFalse(degraded)
        moved = replace(fact, line_start=25, line_end=25)
        stats = {}
        second, degraded = await build_business_documents(
            [moved], client, cache={first[0].stable_key: first[0]}, stats=stats,
        )
        self.assertFalse(degraded)
        self.assertEqual(1, client.summarize.await_count)
        self.assertEqual(1, stats["reused_business_pages"])
        self.assertEqual(25, second[0].references[0]["evidence"][0]["line_start"])

    async def test_changed_fact_regenerates_affected_page(self):
        fact = replace(self.fact, fact_type="explicit-comment")
        client = MagicMock()
        client.summarize = AsyncMock(return_value="## 业务概述\n- 代码中有金额字段。[F1]")
        first, _ = await build_business_documents([fact], client)
        changed = replace(fact, stable_key="business:changed", content="private Long orderAmount;")
        stats = {}
        await build_business_documents(
            [changed], client, cache={first[0].stable_key: first[0]}, stats=stats,
        )
        self.assertEqual(2, client.summarize.await_count)
        self.assertEqual(0, stats["reused_business_pages"])

    async def test_unrelated_business_category_is_reused_after_local_change(self):
        overview_fact = replace(self.fact, stable_key="business:overview",
                                fact_type="explicit-comment", content="// 客户订单金额")
        dictionary_fact = self.fact
        client = MagicMock()
        client.summarize = AsyncMock(return_value="## 业务知识\n- 源码有此声明。[F1]")
        first, _ = await build_business_documents([overview_fact, dictionary_fact], client)
        changed = replace(overview_fact, stable_key="business:new-overview",
                          content="// 客户订单金额校验")
        stats = {}
        second, _ = await build_business_documents(
            [changed, dictionary_fact], client,
            cache={document.stable_key: document for document in first}, stats=stats,
        )
        self.assertEqual(3, client.summarize.await_count)
        self.assertEqual(1, stats["reused_business_pages"])
        self.assertEqual("business-dictionary", second[1].kind)
