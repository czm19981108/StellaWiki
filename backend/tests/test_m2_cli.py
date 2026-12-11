import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import AsyncMock, patch

from stellawiki import batch_import, incremental_report, task_status
from stellawiki.repository_tasks import RepositorySpec


class M2CliTests(unittest.IsolatedAsyncioTestCase):
    async def test_import_json_identifies_single_task(self) -> None:
        connection = AsyncMock()
        output = io.StringIO()
        with patch.object(batch_import, "load_repository_specs", return_value=[
            RepositorySpec("demo", "git@git.example:team/demo.git")
        ]), patch.object(batch_import, "connect_postgres", AsyncMock(return_value=connection)), \
                patch.object(batch_import, "ensure_schema", AsyncMock()), \
                patch.object(batch_import, "import_repositories", AsyncMock(return_value=[42])), \
                redirect_stdout(output):
            await batch_import.run(Path("repos.yaml"), json_output=True)
        self.assertEqual({"count": 1, "task_ids": [42]}, json.loads(output.getvalue()))

    async def test_task_status_json_has_profile_indicator(self) -> None:
        connection = AsyncMock()
        connection.fetch.return_value = [{
            "id": 42, "name": "demo", "status": "succeeded", "attempts": 1,
            "max_attempts": 3, "branch": "main", "commit_id": "a" * 40,
            "heartbeat_at": None, "lease_until": None, "error_summary": None,
            "has_profile": True,
        }]
        output = io.StringIO()
        with patch.object(task_status, "connect_postgres", AsyncMock(return_value=connection)), \
                redirect_stdout(output):
            await task_status.run(20, task_id=42, json_output=True)
        self.assertTrue(json.loads(output.getvalue())["has_profile"])

    async def test_incremental_report_decodes_jsonb_strings(self) -> None:
        connection = AsyncMock()
        connection.fetchrow.return_value = {
            "task_id": 42,
            "reuse_stats": '{"generated_embeddings": 0}',
            "build_stats": '{"total_documents": 3}',
        }
        with patch.object(
            incremental_report, "connect_postgres",
            AsyncMock(return_value=connection),
        ):
            report = await incremental_report.load_report(42)
        self.assertEqual({"generated_embeddings": 0}, report["reuse_stats"])
        self.assertEqual({"total_documents": 3}, report["build_stats"])
