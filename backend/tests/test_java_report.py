import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import AsyncMock, patch

from stellawiki import java_report


class JavaReportTests(unittest.IsolatedAsyncioTestCase):
    async def test_json_report_counts_persisted_m3_facts(self) -> None:
        connection = AsyncMock()
        connection.fetchrow.return_value = {
            "status": "succeeded",
            "commit_id": "a" * 40,
            "profile": {
                "java_analysis": {
                    "components": [{"name": "DemoController"}],
                    "endpoints": [{"path": "/demo"}],
                    "relations": [],
                    "sql_statements": [],
                    "warnings": [],
                }
            },
        }
        output = io.StringIO()
        with patch.object(java_report, "connect_postgres", AsyncMock(return_value=connection)), \
                redirect_stdout(output):
            await java_report.run(7, json_output=True)

        payload = json.loads(output.getvalue())
        self.assertEqual(1, payload["counts"]["components"])
        self.assertEqual("a" * 40, payload["commit_id"])

