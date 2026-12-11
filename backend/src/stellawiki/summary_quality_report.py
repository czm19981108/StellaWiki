"""Report M7 summary completeness and truncation quality gates for one task."""

from __future__ import annotations

import argparse
import asyncio
import json

from stellawiki.scan_store import connect_postgres


async def load_report(task_id: int) -> dict:
    connection = await connect_postgres()
    try:
        row = await connection.fetchrow("""
            SELECT t.id AS task_id, t.status, t.scan_mode, t.commit_id,
                   COALESCE(own.id, reused.id) AS snapshot_id,
                   COALESCE(own.parser_version, reused.parser_version) AS parser_version,
                   (SELECT count(*) FROM knowledge_documents d
                    WHERE d.snapshot_id = COALESCE(own.id, reused.id)
                      AND d.kind = 'module-summary') AS module_summaries,
                   (SELECT COALESCE(max(length(d.content)), 0)
                    FROM knowledge_documents d
                    WHERE d.snapshot_id = COALESCE(own.id, reused.id)
                      AND d.kind = 'module-summary') AS max_module_summary_chars,
                   (SELECT count(*) FROM model_calls c
                    WHERE c.task_id = t.id AND c.request_kind = 'chat') AS chat_calls,
                   (SELECT count(*) FROM model_calls c
                    WHERE c.task_id = t.id AND c.truncated) AS truncated_calls,
                   (SELECT count(*) FROM model_calls c
                    WHERE c.task_id = t.id AND c.finish_reason = 'length') AS finish_length_calls,
                   (SELECT COALESCE(max(c.max_output_tokens), 0) FROM model_calls c
                    WHERE c.task_id = t.id AND c.phase = 'module-summary')
                    AS module_summary_max_tokens,
                   (SELECT count(*) FROM model_calls c
                    WHERE c.task_id = t.id AND c.phase LIKE '%-summary-part')
                    AS summary_part_calls,
                   (SELECT count(*) FROM model_calls c
                    WHERE c.task_id = t.id AND c.phase LIKE '%-summary-reduce')
                    AS summary_reduce_calls
            FROM scan_tasks t
            LEFT JOIN knowledge_snapshots own ON own.task_id = t.id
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
    parser.add_argument("--id", type=int, required=True)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    asyncio.run(run(args.id, args.json))


if __name__ == "__main__":
    main()
