import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import AsyncMock, patch

from stellawiki.cross_repository_report import report


class CrossRepositoryReportTests(unittest.IsolatedAsyncioTestCase):
    async def test_placeholder_candidate_is_accepted_with_two_sided_evidence(self) -> None:
        database = AsyncMock()
        database.fetch.side_effect = [
            [
                {"id": 11, "status": "succeeded", "commit_id": "a" * 40,
                 "profile": {}, "repository_id": 1, "name": "caller",
                 "snapshot_id": 101, "parser_version": "m8-v2"},
                {"id": 12, "status": "succeeded", "commit_id": "b" * 40,
                 "profile": {}, "repository_id": 2, "name": "provider",
                 "snapshot_id": 102, "parser_version": "m8-v2"},
            ],
            [{
                "protocol": "http", "match_status": "candidate",
                "confidence": "medium", "caller_symbol": "Client.call",
                "callee_symbol": "Controller.handle",
                "caller_evidence": {"path": "Client.java"},
                "callee_evidence": {"path": "Controller.java"},
            }],
        ]
        database.fetchval.return_value = 0

        output = io.StringIO()
        with patch(
            "stellawiki.cross_repository_report.connect_postgres",
            new=AsyncMock(return_value=database),
        ), redirect_stdout(output):
            await report(11, 12, "http")

        self.assertIn("confirmed=0 candidate=1 total=1", output.getvalue())
        database.close.assert_awaited_once()

    async def test_no_match_prints_bounded_feign_diagnostic(self) -> None:
        database = AsyncMock()
        database.fetch.side_effect = [
            [
                {
                    "id": 11, "status": "succeeded", "commit_id": "a" * 40,
                    "profile": {"java_analysis": {"remote_calls": [{
                        "target_service": "account-service", "path": "/accounts/{id}",
                    }]}},
                    "repository_id": 1, "name": "caller", "snapshot_id": 101,
                    "parser_version": "m8-v2",
                },
                {
                    "id": 12, "status": "succeeded", "commit_id": "b" * 40,
                    "profile": {"java_analysis": {
                        "service_identities": [{"name": "different-service"}],
                        "endpoints": [{"path": "/accounts/{id}"}],
                    }},
                    "repository_id": 2, "name": "provider", "snapshot_id": 102,
                    "parser_version": "m8-v2",
                },
            ],
            [],
            [{"target": "account-service", "operation_key": "GET /accounts/{}",
              "caller_symbol": "AccountClient.get", "match_rule": "http-no-match"}],
        ]
        database.fetchval.return_value = 0

        output = io.StringIO()
        with patch(
            "stellawiki.cross_repository_report.connect_postgres",
            new=AsyncMock(return_value=database),
        ), redirect_stdout(output), self.assertRaisesRegex(
            AssertionError, "inspect DIAGNOSTIC"
        ):
            await report(11, 12, "http")

        self.assertIn('"caller_remote_call_count": 1', output.getvalue())
        self.assertIn('"provider_service_identity_count": 1', output.getvalue())
        self.assertIn("COALESCE(own.id, reused.id)", database.fetch.await_args_list[0].args[0])
        database.close.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
