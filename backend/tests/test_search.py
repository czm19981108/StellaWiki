import unittest

from stellawiki.search_service import hybrid_results


class SearchTests(unittest.TestCase):
    def test_hybrid_search_fuses_ranked_lists_without_duplicate_documents(self) -> None:
        keyword = [
            {"id": 1, "title": "keyword first", "score": 0.9},
            {"id": 2, "title": "keyword second", "score": 0.8},
        ]
        semantic = [
            {"id": 2, "title": "keyword second", "score": 0.95},
            {"id": 3, "title": "semantic second", "score": 0.7},
        ]

        results = hybrid_results(keyword, semantic, limit=3)

        self.assertEqual([2, 1, 3], [item["id"] for item in results])
        self.assertEqual(3, len({item["id"] for item in results}))
        self.assertIn("keyword_score", results[0])
        self.assertIn("semantic_score", results[0])
