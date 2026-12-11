"""Show persisted M3 Java analysis for one completed scan task."""

import argparse
import asyncio
import json

from stellawiki.scan_store import connect_postgres


async def run(task_id: int, json_output: bool = False) -> None:
    connection = await connect_postgres()
    try:
        row = await connection.fetchrow(
            "SELECT status, commit_id, profile FROM scan_tasks WHERE id = $1", task_id
        )
    finally:
        await connection.close()
    if row is None:
        raise SystemExit(f"task {task_id} not found")
    profile = row["profile"]
    if isinstance(profile, str):
        profile = json.loads(profile)
    analysis = profile.get("java_analysis") if isinstance(profile, dict) else None
    if not isinstance(analysis, dict):
        raise SystemExit(f"task {task_id} has no M3 Java analysis")
    payload = {
        "task_id": task_id,
        "status": row["status"],
        "commit_id": row["commit_id"],
        "counts": {
            "components": len(analysis.get("components", [])),
            "endpoints": len(analysis.get("endpoints", [])),
            "relations": len(analysis.get("relations", [])),
            "sql_statements": len(analysis.get("sql_statements", [])),
            "warnings": len(analysis.get("warnings", [])),
        },
        "java_analysis": analysis,
    }
    if json_output:
        print(json.dumps(payload, ensure_ascii=False, default=str))
        return
    counts = payload["counts"]
    print(f"task={task_id} status={row['status']} commit={row['commit_id'] or '-'}")
    print(" ".join(f"{name}={value}" for name, value in counts.items()))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--id", type=int, required=True, help="completed scan task ID")
    parser.add_argument("--json", action="store_true", help="include extracted facts")
    args = parser.parse_args()
    asyncio.run(run(args.id, args.json))


if __name__ == "__main__":
    main()
