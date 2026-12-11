"""Report M6 reuse and model-call statistics for one scan task."""

from __future__ import annotations

import argparse
import asyncio
import json

from stellawiki.scan_store import connect_postgres


async def load_report(task_id: int) -> dict:
    connection = await connect_postgres()
    try:
        row = await connection.fetchrow("""
            SELECT t.id AS task_id, t.status, t.scan_mode, t.branch, t.commit_id,
                   t.reuse_stats, t.reused_snapshot_id,
                   COALESCE(own.id, reused.id) AS snapshot_id,
                   COALESCE(own.build_stats, reused.build_stats) AS build_stats,
                   COALESCE(own.document_count, reused.document_count) AS document_count,
                   count(c.id) AS model_calls,
                   count(c.id) FILTER (WHERE c.request_kind = 'chat') AS chat_calls,
                   count(c.id) FILTER (WHERE c.request_kind = 'embedding') AS embedding_calls
            FROM scan_tasks t
            LEFT JOIN knowledge_snapshots own ON own.task_id = t.id
            LEFT JOIN knowledge_snapshots reused ON reused.id = t.reused_snapshot_id
            LEFT JOIN model_calls c ON c.task_id = t.id
            WHERE t.id = $1
            GROUP BY t.id, own.id, reused.id
        """, task_id)
    finally:
        await connection.close()
    if row is None:
        raise SystemExit(f"task {task_id} not found")
    report = dict(row)
    for field in ("reuse_stats", "build_stats"):
        value = report.get(field)
        if isinstance(value, str):
            report[field] = json.loads(value)
    return report


async def run(task_id: int, json_output: bool) -> None:
    report = await load_report(task_id)
    if json_output:
        print(json.dumps(report, default=str, ensure_ascii=False))
        return
    for key, value in report.items():
        print(f"{key}={value if value is not None else '-'}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--id", type=int, required=True)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    asyncio.run(run(args.id, args.json))


if __name__ == "__main__":
    main()
