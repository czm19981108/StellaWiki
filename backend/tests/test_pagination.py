import unittest

from stellawiki.pagination import effective_page_number, page_metadata, total_pages


class PaginationTests(unittest.TestCase):
    def test_page_metadata_keeps_empty_collection_on_page_one(self) -> None:
        self.assertEqual(
            {"page": 1, "page_size": 20, "total": 0, "total_pages": 1},
            page_metadata(1, 20, 0),
        )

    def test_last_page_and_clamping(self) -> None:
        self.assertEqual(3, total_pages(45, 20))
        self.assertEqual(3, effective_page_number(99, 20, 45))
        self.assertEqual(1, effective_page_number(2, 20, 0))


if __name__ == "__main__":
    unittest.main()
