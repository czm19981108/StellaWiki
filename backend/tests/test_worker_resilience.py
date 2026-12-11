import asyncio
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

sys.modules.setdefault("aio_pika", MagicMock())
sys.modules.setdefault("asyncpg", MagicMock())

from stellawiki.worker import keep_lease, stop_lease


class WorkerResilienceTests(unittest.IsolatedAsyncioTestCase):
    async def test_keep_lease_retries_after_transient_database_failure(self) -> None:
        database = MagicMock()
        pool = MagicMock()
        pool.acquire.return_value.__aenter__ = AsyncMock(return_value=database)
        pool.acquire.return_value.__aexit__ = AsyncMock(return_value=None)

        sleeps = [None, None, asyncio.CancelledError()]
        with (
            patch("stellawiki.worker.asyncio.sleep", new=AsyncMock(side_effect=sleeps)),
            patch("stellawiki.worker.logger.exception"),
            patch(
                "stellawiki.worker.heartbeat",
                new=AsyncMock(side_effect=[TimeoutError("database timeout"), None]),
            ) as heartbeat_mock,
        ):
            with self.assertRaises(asyncio.CancelledError):
                await keep_lease(pool, 42, 3)

        self.assertEqual(2, heartbeat_mock.await_count)

    async def test_stop_lease_absorbs_a_completed_heartbeat_failure(self) -> None:
        async def failed_lease() -> None:
            raise TimeoutError("database timeout")

        lease = asyncio.create_task(failed_lease())
        await asyncio.sleep(0)
        with patch("stellawiki.worker.logger.exception"):
            await stop_lease(lease, 42, 3)
