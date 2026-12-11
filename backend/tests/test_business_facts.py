import tempfile
import unittest
from pathlib import Path

from stellawiki.business_facts import extract_business_facts


class BusinessFactsTests(unittest.TestCase):
    def test_extracts_literal_evidence_without_names_or_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "service" / "src" / "test").mkdir(parents=True)
            (root / "README.md").write_text(
                "# Order Service\n本系统处理客户订单。\n"
                "# 业务规则\n客户订单金额必须大于零。\n有效期为30天。\n"
                "```\n客户密码 password=hidden\n```\n", encoding="utf-8"
            )
            (root / "service" / "OrderDTO.java").write_text(
                "class OrderDTO {\n"
                "  // 订单金额按分计量\n"
                "  @Min(1)\n"
                "  private Integer amount;\n"
                "  private String customerId;\n"
                "  private String apiToken;\n"
                "}\n", encoding="utf-8"
            )
            (root / "service" / "src" / "test" / "OrderTest.java").write_text(
                "assertEquals(1, order.amount());\n", encoding="utf-8"
            )
            (root / "service" / "OrderStatus.java").write_text(
                "enum OrderStatus {\n"
                "  PENDING(\"待处理\"),\n"
                "  FINISHED(\"完成\");\n"
                "}\n", encoding="utf-8"
            )
            (root / "service" / "OrderLimits.java").write_text(
                "class OrderLimits {\n"
                "  public static final int MAX_ORDER_AMOUNT = 10000;\n"
                "  public static final String API_SECRET = \"hidden\";\n"
                "}\n", encoding="utf-8"
            )
            (root / "service" / "order.py").write_text(
                "# 客户订单完成后不可再次支付\n"
                "def pay(order): pass\n", encoding="utf-8"
            )
            (root / "service" / "order.ts").write_text(
                "// 客户订单完成后不可再次支付\n"
                "export const pay = () => true;\n", encoding="utf-8"
            )
            stats = {}
            facts = extract_business_facts(root, ["service"], stats)
            kinds = {fact.fact_type for fact in facts}
            self.assertTrue({"document-statement", "explicit-comment", "validation",
                             "model-field", "test-assertion", "enum-value", "constant"} <= kinds, kinds)
            self.assertTrue(all(fact.path and fact.line_start > 0 for fact in facts))
            self.assertTrue(all("apiToken" not in fact.content and "API_SECRET" not in fact.content
                                for fact in facts))
            self.assertTrue(any(fact.content == "有效期为30天。" for fact in facts))
            self.assertTrue(any(fact.content == "本系统处理客户订单。" for fact in facts))
            self.assertEqual(2, sum(fact.fact_type == "enum-value" for fact in facts))
            validation = next(fact for fact in facts if fact.fact_type == "validation")
            self.assertEqual((3, 4), (validation.line_start, validation.line_end))
            self.assertEqual(len(facts), len({fact.stable_key for fact in facts}))
            self.assertEqual(len(facts), stats["extracted_facts"])
            self.assertEqual(2, stats["facts_by_type"]["enum-value"])
            self.assertGreater(stats["sensitive_excerpts"], 0)
            self.assertTrue(any(fact.path == "service/order.py" for fact in facts))
            self.assertTrue(any(fact.path == "service/order.ts" for fact in facts))
            for fact in facts:
                source = (root / fact.path).read_text(encoding="utf-8").splitlines()
                excerpt = " ".join(line.strip() for line in source[fact.line_start - 1:fact.line_end])
                self.assertIn(fact.content, excerpt)

            (root / "README.md").write_text(
                "\n# 业务规则\n客户订单金额必须大于零。\n", encoding="utf-8"
            )
            after = extract_business_facts(root, ["service"])
            before_key = next(fact.stable_key for fact in facts
                              if fact.content == "客户订单金额必须大于零。")
            after_key = next(fact.stable_key for fact in after
                             if fact.content == "客户订单金额必须大于零。")
            self.assertEqual(before_key, after_key)

    def test_sparse_repository_and_technical_assertions_have_no_candidates(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "src" / "test").mkdir(parents=True)
            (root / "README.md").write_text("# Build\nRun npm install.\n", encoding="utf-8")
            (root / "docs").mkdir()
            (root / "docs" / "rules.md").write_text(
                "## 标注规则\n代码移植必须标注来源。\n"
                "## 客户端配置\n安装前检查网络。\n", encoding="utf-8"
            )
            (root / "src" / "test" / "ParserTest.java").write_text(
                "assertEquals(2, parser.size());\n", encoding="utf-8"
            )
            self.assertEqual([], extract_business_facts(root, []))
