"""M8 acceptance report for a real pair of repositories."""

from __future__ import annotations

import argparse
import asyncio
import json

from stellawiki.scan_store import connect_postgres


def _analysis(row) -> dict:
    profile = row["profile"] or {}
    if isinstance(profile, str):
        profile = json.loads(profile)
    value = (profile.get("code_analysis") or profile.get("java_analysis")) if isinstance(profile, dict) else None
    return value if isinstance(value, dict) else {}


async def report(caller_task_id: int, provider_task_id: int, protocol: str) -> None:
    database = await connect_postgres()
    try:
        tasks = await database.fetch("""
            SELECT t.id, t.status, t.commit_id, t.profile,
                   r.id AS repository_id, r.name,
                   COALESCE(own.id, reused.id) AS snapshot_id,
                   COALESCE(own.parser_version, reused.parser_version) AS parser_version
            FROM scan_tasks t JOIN repositories r ON r.id = t.repository_id
            LEFT JOIN knowledge_snapshots own
              ON own.task_id = t.id AND own.status = 'published'
            LEFT JOIN knowledge_snapshots reused
              ON reused.id = t.reused_snapshot_id AND reused.status = 'published'
            WHERE t.id = ANY($1::bigint[])
        """, [caller_task_id, provider_task_id])
        by_id = {row["id"]: row for row in tasks}
        assert set(by_id) == {caller_task_id, provider_task_id}, "task not found"
        for task_id, row in by_id.items():
            assert row["status"] == "succeeded", f"task {task_id} is not succeeded"
            assert row["snapshot_id"] is not None, f"task {task_id} has no published snapshot"
            assert row["parser_version"] in {"m8-v2", "m9-wiki-v1", "m9-wiki-v2", "m9-wiki-v3", "m9-wiki-v4", "m9-wiki-v5"}, (
                f"task {task_id} is not an M8-compatible snapshot"
            )
            assert len(row["commit_id"] or "") == 40, f"task {task_id} commit is not 40 characters"
        caller = by_id[caller_task_id]
        provider = by_id[provider_task_id]
        rows = await database.fetch("""
            SELECT protocol, match_status, confidence, caller_symbol, callee_symbol,
                   caller_evidence, callee_evidence
            FROM cross_repository_calls
            WHERE caller_repository_id = $1 AND callee_repository_id = $2
              AND protocol = $3 ORDER BY id
        """, caller["repository_id"], provider["repository_id"], protocol)
        if not rows:
            caller_analysis = _analysis(caller)
            provider_analysis = _analysis(provider)
            unresolved = await database.fetch("""
                SELECT target, operation_key, caller_symbol, match_rule
                FROM cross_repository_calls
                WHERE caller_repository_id = $1 AND protocol = $2
                  AND match_status = 'unresolved'
                ORDER BY id LIMIT 20
            """, caller["repository_id"], protocol)
            reverse_count = await database.fetchval("""
                SELECT count(*) FROM cross_repository_calls
                WHERE caller_repository_id = $1 AND callee_repository_id = $2
                  AND protocol = $3
            """, provider["repository_id"], caller["repository_id"], protocol)
            remote_calls = caller_analysis.get("remote_calls", [])
            service_identities = provider_analysis.get("service_identities", [])
            http_endpoints = provider_analysis.get("endpoints", [])
            diagnostic = {
                "caller": caller["name"],
                "provider": provider["name"],
                "protocol": protocol,
                "caller_remote_call_count": len(remote_calls),
                "caller_remote_call_sample": remote_calls[:20],
                "provider_service_identity_count": len(service_identities),
                "provider_service_identities": service_identities[:20],
                "provider_http_endpoint_count": len(http_endpoints),
                "provider_http_endpoint_sample": http_endpoints[:20],
                "unresolved_calls": [dict(row) for row in unresolved],
                "reverse_edges": reverse_count,
            }
            print("DIAGNOSTIC " + json.dumps(diagnostic, ensure_ascii=False, default=str))
            raise AssertionError(
                "no cross-repository calls matched; inspect DIAGNOSTIC for "
                "Feign targets, Spring service identities, routes, or reversed task IDs"
            )
        confirmed = [row for row in rows if row["match_status"] == "confirmed"]
        candidates = [row for row in rows if row["match_status"] == "candidate"]
        accepted = [*confirmed, *candidates]
        assert accepted, "no confirmed or candidate cross-repository calls"
        for row in accepted:
            assert row["caller_symbol"] and row["callee_symbol"]
            caller_evidence = row["caller_evidence"]
            callee_evidence = row["callee_evidence"]
            if isinstance(caller_evidence, str):
                caller_evidence = json.loads(caller_evidence)
            if isinstance(callee_evidence, str):
                callee_evidence = json.loads(callee_evidence)
            assert caller_evidence.get("path")
            assert callee_evidence.get("path")
        model_calls = await database.fetchval("""
            SELECT count(*) FROM model_calls
            WHERE task_id = ANY($1::bigint[]) AND phase = 'cross-repository-resolution'
        """, [caller_task_id, provider_task_id])
        assert model_calls == 0, "cross-repository resolution must not call a model"
        print(
            f"PASS protocol={protocol} caller={caller['name']} provider={provider['name']} "
            f"confirmed={len(confirmed)} candidate={len(candidates)} "
            f"total={len(rows)} model_calls=0"
        )
    finally:
        await database.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--caller-task", type=int, required=True)
    parser.add_argument("--provider-task", type=int, required=True)
    parser.add_argument("--protocol", choices=("dubbo", "http", "kafka", "rocketmq"), required=True)
    args = parser.parse_args()
    asyncio.run(report(args.caller_task, args.provider_task, args.protocol))


if __name__ == "__main__":
    main()
