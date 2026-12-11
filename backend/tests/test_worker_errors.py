import unittest

from stellawiki.errors import failure_summary
from stellawiki.knowledge import KnowledgeBuilder
from stellawiki.worker import _source_backed_fallback_documents
from tests.test_knowledge import FakeModelClient, profile_fixture


class WorkerErrorTests(unittest.TestCase):
    def test_degraded_generation_deduplicates_relations_before_publication(self) -> None:
        builder = KnowledgeBuilder(FakeModelClient())
        documents = _source_backed_fallback_documents(builder, profile_fixture())

        self.assertEqual(len(documents), len({item.stable_key for item in documents}))
        relation = next(item for item in documents if item.kind == "relation")
        self.assertEqual(2, len(relation.evidence))
        self.assertTrue(all(item.source_hash and item.embedding_hash for item in documents))

    def test_reports_constraint_name_without_database_values(self) -> None:
        class UniqueViolationError(Exception):
            constraint_name = "cross_repository_calls_edge_key_key"

        summary = failure_summary(UniqueViolationError("duplicate key=(secret-value)"))

        self.assertEqual(
            "UniqueViolationError: constraint=cross_repository_calls_edge_key_key",
            summary,
        )
        self.assertNotIn("secret-value", summary)


if __name__ == "__main__":
    unittest.main()
