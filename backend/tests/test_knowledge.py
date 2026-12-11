import unittest
from unittest.mock import patch

from stellawiki.knowledge import KnowledgeBuilder, KnowledgeDocument, snapshot_checksum
from stellawiki.model_client import SummaryTruncatedError


class FakeModelClient:
    chat_model = "chat-test"
    embedding_model = "embedding-test"
    dimensions = 3

    def __init__(self) -> None:
        self.summary_inputs: list[str] = []
        self.summary_phases: list[str] = []
        self.summary_limits: list[int | None] = []
        self.embedding_batches: list[list[str]] = []

    async def summarize(self, facts: str, phase: str = "summary",
                        max_tokens: int | None = None) -> str:
        self.summary_inputs.append(facts)
        self.summary_phases.append(phase)
        self.summary_limits.append(max_tokens)
        return f"summary-{len(self.summary_inputs)}"

    async def embed(self, texts: list[str], phase: str = "embedding") -> list[list[float]]:
        self.embedding_batches.append(texts)
        return [[float(index), 0.5, 1.0] for index, _ in enumerate(texts, start=1)]


def profile_fixture() -> dict:
    evidence = {"path": "service/src/main/java/Demo.java", "line_start": 5, "line_end": 5}
    return {
        "modules": ["service"],
        "java_analysis": {
            "components": [{
                "qualified_name": "demo.DemoController", "kind": "controller",
                "module": "service", "evidence": evidence,
            }],
            "endpoints": [{
                "controller": "demo.DemoController", "handler": "getDemo",
                "http_methods": ["GET"], "path": "/demo", "evidence": evidence,
            }],
            "sql_statements": [{
                "namespace": "demo.DemoMapper", "statement_id": "find",
                "command": "SELECT", "sql": "select * from demo",
                "tables": ["demo"], "evidence": evidence,
            }],
            "relations": [{
                "source": "demo.DemoController", "kind": "injects",
                "target": "demo.DemoService", "evidence": evidence,
            }, {
                "source": "demo.DemoController", "kind": "injects",
                "target": "demo.DemoService", "evidence": {
                    "path": evidence["path"], "line_start": 6, "line_end": 6,
                },
            }],
        },
    }


class KnowledgeBuilderTests(unittest.IsolatedAsyncioTestCase):
    async def test_m7_digest_input_default_is_bounded(self) -> None:
        with patch.dict("os.environ", {}, clear=True):
            builder = KnowledgeBuilder(FakeModelClient())

        self.assertEqual(6000, builder.summary_input_chars)

    async def test_wiki_page_output_default_is_4800_tokens(self) -> None:
        with patch.dict("os.environ", {}, clear=True):
            builder = KnowledgeBuilder(FakeModelClient())

        self.assertEqual(4800, builder.wiki_page_max_tokens)

    async def test_wiki_plan_uses_configured_output_limit(self) -> None:
        with patch.dict("os.environ", {"WIKI_PLAN_MAX_TOKENS": "14400"}):
            client = FakeModelClient()
            await KnowledgeBuilder(client).build(
                "demo", "main", "a" * 40, profile_fixture(), embed=False,
            )
        self.assertEqual(14400, client.summary_limits[
            client.summary_phases.index("wiki-plan")
        ])

    async def test_wiki_fact_number_has_published_reference(self) -> None:
        class CitingClient(FakeModelClient):
            async def summarize(self, facts: str, phase: str = "summary",
                                max_tokens: int | None = None) -> str:
                result = await super().summarize(facts, phase, max_tokens)
                if phase == "wiki-page":
                    return "## 页面概览\n模块事实可以核对。[F1]"
                return result

        documents = await KnowledgeBuilder(CitingClient()).build(
            "demo", "main", "a" * 40, profile_fixture()
        )
        pages = [item for item in documents if item.kind == "wiki-page"]
        self.assertTrue(pages)
        for page in pages:
            self.assertEqual("## 页面概览\n模块事实可以核对。[F1]", page.content)
            self.assertEqual([1], [item["number"] for item in page.references])
            self.assertTrue(page.references[0]["stable_key"])
            self.assertTrue(page.references[0]["content"])
            self.assertEqual("service/src/main/java/Demo.java",
                             page.references[0]["evidence"][0]["path"])

    async def test_wiki_page_budget_uses_knowledge_complexity_not_language(self) -> None:
        def documents(counts: dict[str, int]) -> list[KnowledgeDocument]:
            return [
                KnowledgeDocument(
                    kind=kind, stable_key=f"{kind}:{index}", title=f"{kind} {index}",
                    content="fact", evidence=[{
                        "path": f"src/{kind}-{index}.txt", "line_start": 1, "line_end": 1,
                    }],
                )
                for kind, count in counts.items() for index in range(count)
            ]

        builder = KnowledgeBuilder(FakeModelClient())
        small = documents({"repository-summary": 1, "module-summary": 1, "component": 8})
        medium = documents({
            "repository-summary": 1, "module-summary": 4, "component": 40,
            "http-endpoint": 30, "relation": 20, "sql": 15,
            "remote-call": 5, "message-endpoint": 5,
        })
        large = documents({
            "repository-summary": 1, "module-summary": 12, "component": 300,
            "http-endpoint": 100, "relation": 100, "sql": 60,
            "remote-call": 30, "message-endpoint": 20,
        })

        java_budget = builder._wiki_complexity(
            {"languages": {"java": {"files": 50, "bytes": 1000}}}, medium
        )["page_budget"]
        python_budget = builder._wiki_complexity(
            {"languages": {"python": {"files": 5, "bytes": 1000}}}, medium
        )["page_budget"]
        self.assertEqual(4, builder._wiki_complexity({}, small)["page_budget"])
        self.assertEqual(9, java_budget)
        self.assertEqual(java_budget, python_budget)
        self.assertEqual(12, builder._wiki_complexity({}, large)["page_budget"])

    async def test_builds_layered_documents_and_batches_embeddings(self) -> None:
        client = FakeModelClient()
        documents = await KnowledgeBuilder(client, batch_size=2).build(
            "demo", "main", "a" * 40, profile_fixture()
        )

        self.assertGreater(len(documents), 6)
        self.assertEqual(
            ["module-summary", "repository-summary", "wiki-plan", "wiki-plan"],
            client.summary_phases[:4],
        )
        self.assertTrue(all(phase == "wiki-page" for phase in client.summary_phases[4:]))
        self.assertEqual((len(documents) + 1) // 2, len(client.embedding_batches))
        self.assertTrue(all(len(document.embedding) == 3 for document in documents))
        relation = next(item for item in documents if item.kind == "relation")
        self.assertEqual(2, len(relation.evidence))
        self.assertIn("module:service", {item.stable_key for item in documents})
        self.assertIn("repository", {item.stable_key for item in documents})
        plan = next(item for item in documents if item.kind == "wiki-plan")
        self.assertIn('"sections"', plan.content)
        self.assertTrue(any(item.kind == "wiki-page" for item in documents))

    async def test_reuses_unchanged_summaries_and_embeddings(self) -> None:
        first_client = FakeModelClient()
        first_builder = KnowledgeBuilder(first_client, batch_size=2)
        first = await first_builder.build(
            "demo", "main", "a" * 40, profile_fixture()
        )

        second_client = FakeModelClient()
        second_builder = KnowledgeBuilder(
            second_client, batch_size=2,
            cache={document.stable_key: document for document in first},
        )
        second = await second_builder.build(
            "demo", "main", "b" * 40, profile_fixture()
        )

        self.assertEqual(["wiki-plan", "wiki-plan"], second_client.summary_phases)
        self.assertEqual([], second_client.embedding_batches)
        self.assertEqual(2, second_builder.stats["reused_summaries"])
        self.assertEqual(len(second), second_builder.stats["reused_embeddings"])
        self.assertEqual(0, second_builder.stats["generated_embeddings"])
        self.assertTrue(all(document.source_hash for document in second))
        self.assertTrue(all(document.embedding_hash for document in second))

    async def test_regenerates_summaries_when_module_facts_change(self) -> None:
        first = await KnowledgeBuilder(FakeModelClient()).build(
            "demo", "main", "a" * 40, profile_fixture()
        )
        changed = profile_fixture()
        changed["java_analysis"]["sql_statements"][0]["sql"] = "select id from demo"
        client = FakeModelClient()
        builder = KnowledgeBuilder(
            client, cache={document.stable_key: document for document in first}
        )

        await builder.build("demo", "main", "b" * 40, changed)

        self.assertEqual(1, client.summary_phases.count("module-summary"))
        self.assertEqual(0, client.summary_phases.count("repository-summary"))
        self.assertGreaterEqual(client.summary_phases.count("wiki-page"), 1)
        self.assertEqual(1, builder.stats["generated_summaries"])
        self.assertEqual(1, builder.stats["reused_summaries"])

    async def test_checksum_covers_metadata_content_and_embeddings(self) -> None:
        documents = await KnowledgeBuilder(FakeModelClient()).build(
            "demo", "main", "a" * 40, profile_fixture()
        )
        metadata = {"embedding_model": "one"}
        first = snapshot_checksum(1, "a" * 40, documents, metadata)
        self.assertEqual(first, snapshot_checksum(1, "a" * 40, documents, metadata))
        documents[0].embedding[0] += 0.1
        self.assertNotEqual(first, snapshot_checksum(1, "a" * 40, documents, metadata))
        self.assertNotEqual(
            snapshot_checksum(1, "a" * 40, documents, metadata),
            snapshot_checksum(1, "a" * 40, documents, {"embedding_model": "two"}),
        )

    async def test_large_module_uses_bounded_digest_without_llm_reduction(self) -> None:
        profile = profile_fixture()
        template = profile["java_analysis"]["endpoints"][0]
        profile["java_analysis"]["endpoints"] = [
            {**template, "handler": f"handler{index}", "path": f"/demo/{index}"}
            for index in range(30)
        ]
        client = FakeModelClient()
        documents = await KnowledgeBuilder(
            client, summary_input_chars=2000,
            module_summary_max_tokens=2400,
            repository_summary_max_tokens=2400,
        ).build("demo", "main", "a" * 40, profile)

        self.assertEqual(["module-summary", "repository-summary"], client.summary_phases[:2])
        self.assertIn("wiki-plan", client.summary_phases)
        self.assertIn("wiki-page", client.summary_phases)
        module_prompt = client.summary_inputs[0]
        self.assertIn("bounded-structural-digest-v1", module_prompt)
        self.assertIn('"endpoints": 30', module_prompt)
        self.assertIn("完整逐项事实已保存为独立知识文档", module_prompt)
        self.assertNotIn("module-summary-part", client.summary_phases)
        self.assertNotIn("module-summary-reduce", client.summary_phases)
        self.assertIn(2400, client.summary_limits)
        self.assertTrue(any(item.kind == "module-summary" for item in documents))

    async def test_dynamic_wiki_plan_is_normalized_and_grounded(self) -> None:
        class PlanningClient(FakeModelClient):
            async def summarize(self, facts: str, phase: str = "summary",
                                max_tokens: int | None = None) -> str:
                self.summary_inputs.append(facts)
                self.summary_phases.append(phase)
                self.summary_limits.append(max_tokens)
                if phase == "wiki-plan":
                    return '''{"sections":[{"id":"overview","title":"项目概述","pages":[{"id":"project-map","title":"项目全景","objective":"说明仓库边界","document_kinds":["repository-summary","unknown"]}]},{"id":"data","title":"数据流","pages":[{"id":"data-access","title":"数据访问","objective":"说明可确认的数据访问","document_kinds":["sql"]}]}]}'''
                return f"summary-{len(self.summary_inputs)}"

        client = PlanningClient()
        documents = await KnowledgeBuilder(client).build(
            "demo", "main", "a" * 40, profile_fixture()
        )

        keys = {item.stable_key for item in documents}
        self.assertIn("wiki:overview:project-map", keys)
        self.assertIn("wiki:data:data-access", keys)
        self.assertNotIn("unknown", next(
            item.content for item in documents if item.kind == "wiki-plan"
        ))
        page_prompt = next(
            prompt for prompt, phase in zip(client.summary_inputs, client.summary_phases)
            if phase == "wiki-page"
        )
        self.assertIn("```mermaid", page_prompt)
        self.assertIn("源码证据", page_prompt)
        self.assertIn("禁止根据名称猜测业务语义", page_prompt)
        self.assertIn("同类页面格式契约", page_prompt)
        self.assertIn("A[\"文字\"]", page_prompt)
        self.assertIn("严禁单引号标签", page_prompt)

    async def test_integration_page_uses_stable_output_contract(self) -> None:
        builder = KnowledgeBuilder(FakeModelClient())
        prompt = builder._wiki_page_prompt(
            "caller", "main", "a" * 40,
            {
                "section_id": "integration", "section_title": "外部系统集成",
                "title": "远程调用关系", "objective": "说明出站调用",
            },
            [KnowledgeDocument(
                kind="remote-call", stable_key="remote:demo", title="远程调用",
                content="consumer dubbo demo.Service", evidence=[{
                    "path": "src/main/java/Demo.java", "line_start": 8,
                    "line_end": 8,
                }],
            )],
        )
        self.assertIn("## 出站调用清单", prompt)
        self.assertIn("调用方 | 协议与方向 | 目标服务或接口 | 操作 | 源码证据", prompt)
        self.assertIn("HTTP/Feign、Dubbo/RPC 和消息调用", prompt)
        self.assertIn("consumer/provider", prompt)

    async def test_dubbo_consumer_forces_outbound_integration_page(self) -> None:
        class OverviewOnlyClient(FakeModelClient):
            async def summarize(self, facts: str, phase: str = "summary",
                                max_tokens: int | None = None) -> str:
                self.summary_inputs.append(facts)
                self.summary_phases.append(phase)
                self.summary_limits.append(max_tokens)
                if phase == "wiki-plan":
                    return '''{"sections":[{"id":"overview","title":"项目概述","pages":[{"id":"project-map","title":"项目全景","objective":"说明仓库边界","document_kinds":["repository-summary"]}]}]}'''
                return f"summary-{len(self.summary_inputs)}"

        profile = profile_fixture()
        profile["java_analysis"]["rpc_endpoints"] = [{
            "direction": "consumer", "protocol": "dubbo",
            "interface": "demo.api.RemoteService", "group": "demo",
            "version": "1.0.0", "symbol": "demo.client.RemoteClient",
            "evidence": {
                "path": "service/src/main/java/RemoteClient.java",
                "line_start": 12, "line_end": 12,
            },
        }]

        client = OverviewOnlyClient()
        documents = await KnowledgeBuilder(client).build(
            "demo", "main", "a" * 40, profile
        )

        plan = next(item for item in documents if item.kind == "wiki-plan")
        self.assertIn("outbound-integrations", plan.content)
        self.assertIn("rpc-endpoint", plan.content)
        outbound = next(
            item for item in documents
            if item.stable_key == "wiki:integration:outbound-integrations"
        )
        self.assertIn("方向=consumer 协议=dubbo", next(
            prompt for prompt, phase in zip(client.summary_inputs, client.summary_phases)
            if phase == "wiki-page" and "外部调用与协议集成" in prompt
        ))
        self.assertTrue(outbound.evidence)

    async def test_truncated_wiki_plan_falls_back_to_bounded_pages(self) -> None:
        class TruncatedPlanClient(FakeModelClient):
            async def summarize(self, facts: str, phase: str = "summary",
                                max_tokens: int | None = None) -> str:
                self.summary_inputs.append(facts)
                self.summary_phases.append(phase)
                self.summary_limits.append(max_tokens)
                if phase == "wiki-plan":
                    raise SummaryTruncatedError("planner output reached its limit")
                return f"summary-{len(self.summary_inputs)}"

        client = TruncatedPlanClient()
        builder = KnowledgeBuilder(client)
        documents = await builder.build(
            "demo", "main", "a" * 40, profile_fixture()
        )

        plan = next(item for item in documents if item.kind == "wiki-plan")
        self.assertIn("project-overview", plan.content)
        self.assertGreaterEqual(sum(item.kind == "wiki-page" for item in documents), 1)
        self.assertEqual("SummaryTruncatedError", builder.stats["wiki_plan_fallback_reason"])

    async def test_runtime_wiki_plan_falls_back_without_losing_summaries(self) -> None:
        class FailingPlanClient(FakeModelClient):
            async def summarize(self, facts: str, phase: str = "summary",
                                max_tokens: int | None = None) -> str:
                self.summary_inputs.append(facts)
                self.summary_phases.append(phase)
                self.summary_limits.append(max_tokens)
                if phase == "wiki-plan":
                    raise RuntimeError("chat response returned an empty summary")
                return f"summary-{len(self.summary_inputs)}"

        client = FailingPlanClient()
        builder = KnowledgeBuilder(client)
        documents = await builder.build("demo", "main", "a" * 40, profile_fixture())

        self.assertEqual("RuntimeError", builder.stats["wiki_plan_fallback_reason"])
        self.assertIn("module:service", {item.stable_key for item in documents})
        self.assertIn("repository", {item.stable_key for item in documents})
        self.assertTrue(any(item.kind == "wiki-page" for item in documents))

    async def test_invalid_plan_falls_back_and_is_retried_on_next_scan(self) -> None:
        first_builder = KnowledgeBuilder(FakeModelClient())
        first = await first_builder.build(
            "demo", "main", "a" * 40, profile_fixture(), embed=False,
        )
        self.assertEqual("InvalidPlan", first_builder.stats["wiki_plan_fallback_reason"])
        self.assertEqual("invalid-json", first_builder.stats["wiki_plan_invalid_reason"])
        self.assertTrue(first_builder.stats["wiki_plan_repair_attempted"])
        self.assertFalse(first_builder.stats["wiki_plan_repair_succeeded"])

        second_client = FakeModelClient()
        await KnowledgeBuilder(
            second_client, cache={item.stable_key: item for item in first},
        ).build("demo", "main", "b" * 40, profile_fixture(), embed=False)
        self.assertIn("wiki-plan", second_client.summary_phases)

    async def test_invalid_plan_gets_one_validated_repair_before_fallback(self) -> None:
        class RepairingClient(FakeModelClient):
            async def summarize(self, facts: str, phase: str = "summary",
                                max_tokens: int | None = None) -> str:
                result = await super().summarize(facts, phase, max_tokens)
                if phase == "wiki-plan" and self.summary_phases.count("wiki-plan") == 2:
                    return ('{"sections":[{"id":"overview","title":"项目概述",'
                            '"pages":[{"id":"project-map","title":"项目全景",'
                            '"objective":"说明仓库边界",'
                            '"document_kinds":["repository-summary"]}]}]}')
                return result

        client = RepairingClient()
        builder = KnowledgeBuilder(client)
        documents = await builder.build(
            "demo", "main", "a" * 40, profile_fixture(), embed=False,
        )
        self.assertEqual(2, client.summary_phases.count("wiki-plan"))
        self.assertTrue(builder.stats["wiki_plan_repair_attempted"])
        self.assertTrue(builder.stats["wiki_plan_repair_succeeded"])
        self.assertEqual("invalid-json", builder.stats["wiki_plan_invalid_reason"])
        self.assertIsNone(builder.stats["wiki_plan_fallback_reason"])
        self.assertIn("project-map", next(
            item.content for item in documents if item.kind == "wiki-plan"
        ))

    async def test_failed_wiki_page_keeps_other_pages_and_retries_next_scan(self) -> None:
        class FailingPageClient(FakeModelClient):
            async def summarize(self, facts: str, phase: str = "summary",
                                max_tokens: int | None = None) -> str:
                result = await super().summarize(facts, phase, max_tokens)
                if phase == "wiki-page" and self.summary_phases.count("wiki-page") == 1:
                    raise RuntimeError("temporary model failure")
                return result

        builder = KnowledgeBuilder(FailingPageClient())
        first = await builder.build(
            "demo", "main", "a" * 40, profile_fixture(), embed=False,
        )
        fallbacks = builder.stats["wiki_page_fallbacks"]
        self.assertEqual(1, len(fallbacks))
        failed = next(item for item in first if item.stable_key == fallbacks[0]["stable_key"])
        self.assertIn("[F1]", failed.content)
        self.assertTrue(failed.references)
        self.assertTrue(any(
            item.kind == "wiki-page" and item.stable_key != failed.stable_key
            for item in first
        ))

        second_client = FakeModelClient()
        second_builder = KnowledgeBuilder(
            second_client, cache={item.stable_key: item for item in first},
        )
        await second_builder.build(
            "demo", "main", "b" * 40, profile_fixture(), embed=False,
        )
        self.assertIn("wiki-page", second_client.summary_phases)
        self.assertEqual([], second_builder.stats["wiki_page_fallbacks"])

    async def test_truncated_wiki_page_retries_with_fewer_sources(self) -> None:
        class TruncatedOnceClient(FakeModelClient):
            async def summarize(self, facts: str, phase: str = "summary",
                                max_tokens: int | None = None) -> str:
                if phase == "wiki-page" and self.summary_phases.count("wiki-page") == 0:
                    from stellawiki.model_client import SummaryTruncatedError
                    self.summary_inputs.append(facts)
                    self.summary_phases.append(phase)
                    self.summary_limits.append(max_tokens)
                    raise SummaryTruncatedError("output reached limit")
                return await super().summarize(facts, phase, max_tokens)

        client = TruncatedOnceClient()
        builder = KnowledgeBuilder(client)
        documents = await builder.build("demo", "main", "a" * 40,
                                        profile_fixture(), embed=False)
        self.assertEqual(1, len(builder.stats["wiki_page_short_retries"]))
        self.assertEqual([], builder.stats["wiki_page_fallbacks"])
        self.assertTrue(any(document.stable_key == builder.stats["wiki_page_short_retries"][0]
                            for document in documents))
