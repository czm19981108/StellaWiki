"""Report an M4 task's published knowledge snapshot without exposing source code."""

from __future__ import annotations

import argparse
import asyncio
import json

from stellawiki.scan_store import connect_postgres


async def load_report(task_id: int) -> dict:
    connection = await connect_postgres()
    try:
        row = await connection.fetchrow("""
            SELECT t.id AS task_id, t.status AS task_status, t.commit_id,
                   t.scan_mode, t.reuse_stats, t.reused_snapshot_id,
                   r.id AS repository_id, r.name AS repository_name,
                   COALESCE(s.id, reused.id) AS snapshot_id,
                   CASE WHEN reused.id IS NOT NULL THEN 'reused' ELSE s.status END AS snapshot_status,
                   COALESCE(s.parser_version, reused.parser_version) AS parser_version,
                   COALESCE(s.generator_model, reused.generator_model) AS generator_model,
                   COALESCE(s.embedding_model, reused.embedding_model) AS embedding_model,
                   COALESCE(s.embedding_dimensions, reused.embedding_dimensions) AS embedding_dimensions,
                   COALESCE(s.checksum, reused.checksum) AS checksum,
                   COALESCE(s.document_count, reused.document_count) AS document_count,
                   COALESCE(s.build_stats, reused.build_stats) AS build_stats,
                   (SELECT count(*) FROM knowledge_documents d
                    WHERE d.snapshot_id = COALESCE(s.id, reused.id)) AS stored_document_count
            FROM scan_tasks t
            JOIN repositories r ON r.id = t.repository_id
            LEFT JOIN knowledge_snapshots s ON s.task_id = t.id
            LEFT JOIN knowledge_snapshots reused ON reused.id = t.reused_snapshot_id
            WHERE t.id = $1
        """, task_id)
    finally:
        await connection.close()
    if row is None:
        raise SystemExit(f"task {task_id} not found")
    return dict(row)


async def run(task_id: int, json_output: bool) -> None:
    report = await load_report(task_id)
    if json_output:
        print(json.dumps(report, default=str, ensure_ascii=False))
        return
    for key, value in report.items():
        print(f"{key}={value if value is not None else '-'}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task_id", type=int)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    asyncio.run(run(args.task_id, args.json))


if __name__ == "__main__":
    main()
