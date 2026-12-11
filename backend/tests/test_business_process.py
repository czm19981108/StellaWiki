import tempfile
import unittest
from pathlib import Path

from stellawiki.business_facts import BusinessFact, explicit_transition, extract_business_facts
from stellawiki.business_process import build_business_process_documents
from stellawiki.business_links import build_business_technical_links
from stellawiki.knowledge import KnowledgeDocument


def fact(key: str, kind: str, content: str, line: int, group: str = "README.md::业务流程#1") -> BusinessFact:
    return BusinessFact(key, kind, "project-document", ".", content,
                        "README.md", line, line, group)


class BusinessProcessTests(unittest.TestCase):
    def test_explicit_transition_requires_direction_and_distinct_states(self):
        self.assertEqual(("待审核", "已审核"), explicit_transition("状态: 待审核 -> 已审核"))
        self.assertEqual(("待支付", "已支付"), explicit_transition("状态从待支付变更为已支付"))
        self.assertIsNone(explicit_transition("订单状态：待审核、已审核"))
        self.assertIsNone(explicit_transition("状态: 待审核 -> 待审核"))

    def test_extractor_keeps_ordered_document_steps_and_skips_code_fences(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "README.md").write_text(
                "## 业务流程\n1. 提交订单\n2. 审核订单\n状态: 待审核 -> 已审核\n"
                "```\n## 业务流程\n状态: A -> B\n```\n## 技术说明\n1. 启动服务\n"
                "## 业务规则\n状态: 已审核 -> 已发货\n",
                encoding="utf-8",
            )
            facts = extract_business_facts(root, [])
        process = [item for item in facts if item.fact_type.startswith("process-")]
        self.assertEqual(["process-step", "process-step", "process-transition", "process-transition"],
                         [item.fact_type for item in process])
        self.assertEqual(["README.md::业务流程#1"] * 3 + ["README.md"],
                         [item.process_group for item in process])
        self.assertTrue(all(item.content != "状态: A -> B" for item in process))

    def test_extractor_scopes_test_steps_to_named_test(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "OrderTest.java"
            path.write_text(
                "void testSubmitOrder() {\n// 1. 提交订单\n// 2. 等待审核\n}\n"
                "// 3. 此处不属于测试\n"
                "void testCancelOrder() {\n// 1. 取消订单\n// 2. 退还金额\n}\n",
                encoding="utf-8",
            )
            facts = extract_business_facts(root, [])
        steps = [item for item in facts if item.fact_type == "process-step"]
        self.assertEqual(4, len(steps))
        self.assertEqual({"OrderTest.java::testSubmitOrder", "OrderTest.java::testCancelOrder"},
                         {item.process_group for item in steps})

    def test_module_markdown_process_is_scanned_outside_docs_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "order").mkdir()
            (root / "order" / "业务流程.md").write_text(
                "# 订单业务流程\n1. 提交订单\n2. 审核订单\n状态: 待审核 -> 已审核\n",
                encoding="utf-8",
            )
            facts = extract_business_facts(root, ["order"])
        self.assertEqual(3, len([fact for fact in facts
                                 if fact.fact_type.startswith("process-")]))
        self.assertTrue(all(fact.module == "order" for fact in facts))

    def test_no_diagram_from_bare_enum_or_broken_step_sequence(self):
        bare = fact("business:enum", "enum-value", "PENDING, APPROVED", 1)
        broken = [fact("business:one", "process-step", "1. 提交订单", 2),
                  fact("business:three", "process-step", "3. 发货", 3)]
        self.assertEqual([], build_business_process_documents([bare]))
        self.assertEqual([], build_business_process_documents(broken))

    def test_diagrams_contain_only_explicit_edges_and_resolvable_citations(self):
        facts = [
            fact("business:t1", "process-transition", "状态: 待审核 -> 已审核", 4),
            fact("business:t2", "process-transition", "状态: 已审核 -> 已发货", 5),
            fact("business:s1", "process-step", "1. 提交订单", 2),
            fact("business:s2", "process-step", "2. 审核订单", 3),
        ]
        pages = build_business_process_documents(facts)
        self.assertEqual(2, len(pages))
        transition, steps = pages
        self.assertIn('N1["待审核"]', transition.content)
        self.assertIn('N1 -->|"状态迁移 F1"| N2', transition.content)
        self.assertNotIn("已取消", transition.content)
        self.assertEqual({"business:t1", "business:t2"},
                         {item["stable_key"] for item in transition.references})
        self.assertIn('编号顺序 F1 F2', steps.content)
        self.assertEqual("README.md", steps.evidence[0]["path"])

    def test_process_page_can_navigate_to_same_file_technical_evidence(self):
        transition = fact("business:t1", "process-transition", "状态: 待审核 -> 已审核", 8)
        page = build_business_process_documents([transition])[0]
        technical = KnowledgeDocument(
            "component", "component:Order", "Order", "类型=Entity",
            evidence=[{"path": "README.md", "line_start": 12}],
        )
        links = build_business_technical_links([transition], [page, technical])
        self.assertEqual({transition.stable_key, page.stable_key},
                         {link.business_key for link in links})
