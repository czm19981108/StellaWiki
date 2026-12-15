import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from stellawiki.knowledge import KnowledgeDocument
from stellawiki.business_facts import BusinessFact
from stellawiki.scan_store import (
    DuplicateDocumentKeyError, claim_task, ensure_knowledge_schema, fail_task, finish_unchanged_task, heartbeat,
    publish_and_finish_task, update_scan_progress,
)


class ScanStoreM4Tests(unittest.IsolatedAsyncioTestCase):
    async def test_vector_index_dimension_limit(self) -> None:
        for size in (1024, 2000, 2001, 3072):
            connection = AsyncMock()
            await ensure_knowledge_schema(connection, size)
            sql = " ".join(call.args[0] for call in connection.execute.await_args_list)
            self.assertEqual("USING hnsw" in sql, size <= 2000)

    async def test_progress_is_owned_by_attempt_and_does_not_decrease(self) -> None:
        connection = AsyncMock()
        connection.execute.return_value = "UPDATE 1"
        await update_scan_progress(connection, 12, 2, "wiki-page", 6, 3)
        sql, *params = connection.execute.await_args.args
        self.assertIn("attempts = $2", sql)
        self.assertIn("GREATEST", sql)
        self.assertEqual([12, 2, "wiki-page", 6, 3], params)
        connection.execute.return_value = "UPDATE 0"
        with self.assertRaisesRegex(RuntimeError, "lease"):
            await update_scan_progress(connection, 12, 1, "module-summary", 3)

    async def test_duplicate_document_keys_fail_before_database_write(self) -> None:
        connection = MagicMock()
        documents = [
            KnowledgeDocument("relation", "relation:repeated", "A", "first", embedding=[1.0]),
            KnowledgeDocument("relation", "relation:repeated", "A", "second", embedding=[1.0]),
        ]
        with self.assertRaisesRegex(DuplicateDocumentKeyError, "before publication"):
            await publish_and_finish_task(
                connection, 1, 1, 1, "main", "a" * 40, {}, documents,
                "b" * 64, "m9-wiki-v5", "chat", "embedding", 1,
            )
        connection.transaction.assert_not_called()

    async def test_snapshot_and_task_are_published_in_one_transaction(self) -> None:
        connection = MagicMock()
        transaction = AsyncMock()
        connection.transaction.return_value = transaction
        connection.fetchval = AsyncMock(side_effect=[17, 1])
        connection.executemany = AsyncMock()
        connection.execute = AsyncMock(side_effect=["UPDATE 1"] * 6)
        document = KnowledgeDocument(
            kind="component", stable_key="component:demo.Demo", title="Demo",
            content="type=service", evidence=[{"path": "Demo.java", "line_start": 1}],
            embedding=[0.1, 0.2, 0.3],
        )

        with patch(
            "stellawiki.cross_repository.refresh_cross_repository_calls",
            new=AsyncMock(return_value={"impacted_repositories": 1, "written_edges": 0}),
        ):
            snapshot_id = await publish_and_finish_task(
                connection, task_id=3, attempt=1, repository_id=2, branch="main",
                commit="a" * 40, profile={"modules": ["service"]}, documents=[document],
                checksum="b" * 64, parser_version="m4-v1", generator_model="chat",
                embedding_model="embedding", embedding_dimensions=3,
            )

        self.assertEqual(17, snapshot_id)
        transaction.__aenter__.assert_awaited_once()
        transaction.__aexit__.assert_awaited_once()
        connection.executemany.assert_awaited_once()
        self.assertEqual(6, connection.execute.await_count)

    async def test_publication_rejects_missing_embeddings(self) -> None:
        connection = MagicMock()
        document = KnowledgeDocument("component", "one", "One", "content")
        with self.assertRaisesRegex(ValueError, "embeddings"):
            await publish_and_finish_task(
                connection, 1, 1, 1, "main", "a" * 40, {}, [document], "b" * 64,
                "m4-v1", "chat", "embedding", 3,
            )

    async def test_business_facts_are_inserted_in_publication_transaction(self) -> None:
        connection = MagicMock()
        transaction = AsyncMock()
        connection.transaction.return_value = transaction
        connection.fetchval = AsyncMock(side_effect=[17, 1, 1])
        connection.executemany = AsyncMock()
        connection.execute = AsyncMock(side_effect=["UPDATE 1"] * 6)
        document = KnowledgeDocument(
            "component", "component:demo", "Demo", "type=service",
            embedding=[0.1, 0.2, 0.3],
        )
        fact = BusinessFact(
            "business:abc", "validation", "code-constraint", "service",
            "@Min(1) private Integer amount;", "service/Order.java", 3, 4,
        )

        with patch(
            "stellawiki.cross_repository.refresh_cross_repository_calls",
            new=AsyncMock(return_value={}),
        ):
            await publish_and_finish_task(
                connection, 3, 1, 2, "main", "a" * 40, {}, [document],
                "b" * 64, "m9-business-facts-v1", "chat", "embedding", 3,
                business_facts=[fact],
            )

        self.assertEqual(2, connection.executemany.await_count)
        sql, rows = connection.executemany.await_args.args
        self.assertIn("INSERT INTO business_facts", sql)
        self.assertEqual((17, fact.stable_key), rows[0][:2])
        transaction.__aexit__.assert_awaited_once()

    async def test_claim_uses_extended_lease_and_clears_previous_error(self) -> None:
        connection = MagicMock()
        connection.fetchrow = AsyncMock(return_value={"id": 7})

        with patch.dict("os.environ", {"SCAN_LEASE_SECONDS": "300"}):
            await claim_task(connection, 7)

        sql, task_id, lease_seconds = connection.fetchrow.await_args.args
        self.assertIn("error_summary = NULL", sql)
        self.assertIn("started_at = COALESCE(started_at, now())", sql)
        self.assertEqual((7, 300), (task_id, lease_seconds))

    async def test_heartbeat_rejects_an_attempt_that_lost_its_lease(self) -> None:
        connection = MagicMock()
        connection.execute = AsyncMock(return_value="UPDATE 0")

        with self.assertRaisesRegex(RuntimeError, "no longer owned"):
            await heartbeat(connection, 7, 2)

    async def test_non_retryable_failure_is_terminal_on_first_attempt(self) -> None:
        connection = MagicMock()
        connection.execute = AsyncMock(return_value="UPDATE 1")

        await fail_task(
            connection, 7, 1, "SummaryTruncatedError: output truncated",
            retryable=False,
        )

        sql, task_id, summary, attempt, retryable = connection.execute.await_args.args
        self.assertIn("CASE WHEN $4 AND attempts < max_attempts", sql)
        self.assertEqual(
            (7, "SummaryTruncatedError: output truncated", 1, False),
            (task_id, summary, attempt, retryable),
        )

    async def test_unchanged_commit_finishes_without_creating_snapshot(self) -> None:
        connection = MagicMock()
        transaction = AsyncMock()
        connection.transaction.return_value = transaction
        connection.execute = AsyncMock(side_effect=["UPDATE 1", "UPDATE 1", "UPDATE 1"])

        refresh = AsyncMock(return_value={
            "impacted_repositories": 2, "written_edges": 3,
        })
        with patch(
            "stellawiki.cross_repository.refresh_cross_repository_calls",
            new=refresh,
        ):
            await finish_unchanged_task(
                connection, task_id=8, attempt=1, repository_id=2,
                branch="main", commit="a" * 40, snapshot_id=17,
                profile={"modules": ["service"]}, document_count=6,
            )

        transaction.__aenter__.assert_awaited_once()
        transaction.__aexit__.assert_awaited_once()
        first_sql = connection.execute.await_args_list[0].args[0]
        self.assertIn("scan_mode = 'unchanged'", first_sql)
        self.assertIn("reused_snapshot_id = $6", first_sql)
        refresh.assert_awaited_once_with(connection, 2)
        self.assertIn("cross_repository", connection.execute.await_args_list[2].args[2])

    async def test_unchanged_snapshot_backfills_business_facts_without_new_snapshot(self) -> None:
        connection = MagicMock()
        transaction = AsyncMock()
        connection.transaction.return_value = transaction
        connection.fetchval = AsyncMock(return_value=None)
        connection.executemany = AsyncMock()
        connection.execute = AsyncMock(return_value="UPDATE 1")
        fact = BusinessFact(
            "business:abc", "validation", "code-constraint", "service",
            "@Min(1) private Integer amount;", "service/Order.java", 3, 4,
        )

        with patch(
            "stellawiki.cross_repository.refresh_cross_repository_calls",
            new=AsyncMock(return_value={}),
        ):
            await finish_unchanged_task(
                connection, 3, 1, 2, "main", "a" * 40, 17, {}, 1,
                business_facts=[fact],
            )

        connection.executemany.assert_awaited_once()
        self.assertIn("INSERT INTO business_facts", connection.executemany.await_args.args[0])
        self.assertTrue(any(
            "UPDATE knowledge_snapshots SET business_fact_version" in call.args[0]
            for call in connection.execute.await_args_list
        ))
        self.assertFalse(any(
            "INSERT INTO knowledge_snapshots" in call.args[0]
            for call in connection.execute.await_args_list
        ))
        transaction.__aexit__.assert_awaited_once()
