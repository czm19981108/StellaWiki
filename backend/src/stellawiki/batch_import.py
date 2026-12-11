"""Batch-import repository lists from the worker image or a checkout."""

import argparse
import asyncio
import json
from pathlib import Path

from stellawiki.repository_tasks import load_repository_specs
from stellawiki.scan_store import connect_postgres, ensure_schema, import_repositories


async def run(path: Path, json_output: bool = False) -> None:
    specs = load_repository_specs(path)
    connection = await connect_postgres()
    try:
        await ensure_schema(connection)
        ids = await import_repositories(connection, specs)
    finally:
        await connection.close()
    if json_output:
        print(json.dumps({"count": len(specs), "task_ids": ids}))
    else:
        print(f"Imported {len(specs)} repositories; task IDs: {', '.join(map(str, ids))}")
        print("Worker will publish and consume queued tasks; no SSH credentials were stored.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path, help="CSV or YAML file with name and ssh_url")
    parser.add_argument("--json", action="store_true", help="machine-readable task IDs")
    args = parser.parse_args()
    asyncio.run(run(args.file, args.json))


if __name__ == "__main__":
    main()
