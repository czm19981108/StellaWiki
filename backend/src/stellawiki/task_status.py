"""Print recent M2 scan task status without credentials or source contents."""

import argparse
import asyncio
import json

from stellawiki.scan_store import connect_postgres


async def run(limit: int, task_id: int | None = None,
              json_output: bool = False, running_count: bool = False) -> None:
    connection = await connect_postgres()
    try:
        if running_count:
            count = await connection.fetchval(
                "SELECT count(*) FROM scan_tasks WHERE status = 'running'"
            )
            print(count)
            return
        rows = await connection.fetch("""
            SELECT t.id, t.repository_id, r.name, t.status, t.attempts, t.max_attempts,
                   t.branch, t.commit_id, t.heartbeat_at, t.lease_until,
                   t.error_summary, t.scan_mode, t.reuse_stats,
                   t.reused_snapshot_id, t.started_at, t.updated_at,
                   CASE WHEN t.started_at IS NULL THEN NULL
                        ELSE EXTRACT(EPOCH FROM (t.updated_at - t.started_at))::bigint
                   END AS duration_seconds,
                   (t.profile IS NOT NULL) AS has_profile
            FROM scan_tasks t JOIN repositories r ON r.id = t.repository_id
            WHERE ($1::bigint IS NULL OR t.id = $1)
            ORDER BY t.id DESC LIMIT $2
        """, task_id, limit)
    finally:
        await connection.close()
    if task_id is not None and not rows:
        raise SystemExit(f"task {task_id} not found")
    for row in rows:
        if json_output:
            print(json.dumps(dict(row), default=str, ensure_ascii=False))
            continue
        print(f"{row['id']} {row['name']} {row['status']} "
              f"{row['attempts']}/{row['max_attempts']} "
              f"{row['branch'] or '-'} {row['commit_id'] or '-'} "
              f"mode={row['scan_mode'] or '-'} "
              f"heartbeat={row['heartbeat_at'] or '-'} "
              f"error={row['error_summary'] or '-'}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--id", type=int, help="show only this task")
    parser.add_argument("--json", action="store_true", help="one JSON object per task")
    parser.add_argument("--running-count", action="store_true")
    args = parser.parse_args()
    asyncio.run(run(args.limit, args.id, args.json, args.running_count))


if __name__ == "__main__":
    main()
