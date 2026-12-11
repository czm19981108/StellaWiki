"""Deterministic, versioned cross-repository call graph resolution."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from stellawiki.repository_tasks import repository_name_from_ssh


def _analysis(repository: dict[str, Any]) -> dict[str, Any]:
    profile = repository.get("profile") or {}
    if isinstance(profile, str):
        profile = json.loads(profile)
    value = (profile.get("code_analysis") or profile.get("java_analysis")) if isinstance(profile, dict) else None
    return value if isinstance(value, dict) else {}


def _evidence(item: dict[str, Any]) -> dict[str, Any]:
    value = item.get("evidence")
    return value if isinstance(value, dict) else {}


def _normalized_name(value: str) -> str:
    return value.strip().lower().replace("_", "-")


def _service_target(value: str) -> tuple[str, str]:
    """Return the matchable service name while retaining how it was derived."""
    target = value.strip()
    placeholder = re.fullmatch(r"\$\{[^:{}]+:([^{}]+)\}", target)
    if placeholder:
        return _normalized_name(placeholder.group(1)), "placeholder-default"
    return _normalized_name(target), "literal"


def _normalized_path(value: str) -> str:
    path = "/" + value.strip().strip("/")
    path = re.sub(r"\{[^}/]+\}", "{}", path)
    return re.sub(r"/+", "/", path)


def _edge(
    caller: dict[str, Any], callee: dict[str, Any] | None, *, protocol: str,
    operation_key: str, caller_symbol: str, callee_symbol: str | None,
    target: str, status: str, rule: str, confidence: str,
    caller_evidence: dict[str, Any], callee_evidence: dict[str, Any] | None,
) -> dict[str, Any]:
    identity = {
        "caller_snapshot_id": caller["snapshot_id"],
        "callee_snapshot_id": callee["snapshot_id"] if callee else None,
        "protocol": protocol, "operation_key": operation_key,
        "caller_symbol": caller_symbol, "callee_symbol": callee_symbol,
        "target": target, "status": status,
    }
    return {
        "edge_key": hashlib.sha256(json.dumps(
            identity, sort_keys=True, separators=(",", ":")
        ).encode()).hexdigest(),
        "caller_repository_id": caller["id"],
        "caller_snapshot_id": caller["snapshot_id"],
        "callee_repository_id": callee["id"] if callee else None,
        "callee_snapshot_id": callee["snapshot_id"] if callee else None,
        "protocol": protocol, "operation_key": operation_key,
        "caller_symbol": caller_symbol, "callee_symbol": callee_symbol,
        "target": target, "match_status": status, "match_rule": rule,
        "confidence": confidence, "caller_evidence": caller_evidence,
        "callee_evidence": callee_evidence or {},
    }


def resolve_cross_repository_calls(
    repositories: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Resolve only evidence-backed HTTP, Dubbo and message relationships."""
    aliases: dict[str, list[tuple[dict[str, Any], str]]] = {}
    http_endpoints: list[tuple[dict[str, Any], dict[str, Any]]] = []
    rpc_providers: list[tuple[dict[str, Any], dict[str, Any]]] = []
    message_consumers: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for repository in repositories:
        analysis = _analysis(repository)
        explicit = {
            _normalized_name(item.get("name", ""))
            for item in analysis.get("service_identities", []) if item.get("name")
        }
        for alias in explicit:
            aliases.setdefault(alias, []).append((repository, "spring-application-name"))
        name_alias = _normalized_name(repository.get("name", ""))
        if name_alias and name_alias not in explicit:
            aliases.setdefault(name_alias, []).append((repository, "repository-name"))
        http_endpoints.extend((repository, item) for item in analysis.get("endpoints", []))
        rpc_providers.extend(
            (repository, item) for item in analysis.get("rpc_endpoints", [])
            if item.get("direction") == "provider"
        )
        message_consumers.extend(
            (repository, item) for item in analysis.get("message_endpoints", [])
            if item.get("direction") == "consumer"
        )

    output: list[dict[str, Any]] = []
    for caller in repositories:
        analysis = _analysis(caller)
        for call in analysis.get("remote_calls", []):
            methods = set(call.get("http_methods") or ["ANY"])
            target_name, target_rule = _service_target(
                call.get("target_service", "")
            )
            candidates: list[tuple[dict[str, Any], dict[str, Any], str]] = []
            for provider, alias_rule in aliases.get(target_name, []):
                if provider["id"] == caller["id"]:
                    continue
                for endpoint_repository, endpoint in http_endpoints:
                    if endpoint_repository["id"] != provider["id"]:
                        continue
                    endpoint_methods = set(endpoint.get("http_methods") or ["ANY"])
                    if (_normalized_path(call.get("path", "")) ==
                            _normalized_path(endpoint.get("path", "")) and
                            ("ANY" in methods or "ANY" in endpoint_methods or
                             methods & endpoint_methods)):
                        candidates.append((
                            provider, endpoint, f"{alias_rule}:{target_rule}"
                        ))
            output.extend(_edges_for_candidates(
                caller, call, candidates, protocol="http",
                operation_key=(f"{','.join(sorted(methods))} "
                               f"{_normalized_path(call.get('path', ''))}"),
                caller_symbol=call.get("caller", ""),
                target=call.get("target_service", ""),
                callee_symbol=lambda item: f"{item.get('controller', '')}.{item.get('handler', '')}",
                rule=lambda extra: f"feign-spring-route:{extra}",
                confidence=lambda extra: (
                    "high" if extra == "spring-application-name:literal" else "medium"
                ),
                single_status=lambda extra: (
                    "confirmed" if extra == "spring-application-name:literal" else "candidate"
                ),
            ))

        for call in analysis.get("rpc_endpoints", []):
            if call.get("direction") != "consumer":
                continue
            candidates = []
            for provider, endpoint in rpc_providers:
                if provider["id"] == caller["id"] or endpoint.get("interface") != call.get("interface"):
                    continue
                if call.get("group") and endpoint.get("group") != call.get("group"):
                    continue
                if call.get("version") and endpoint.get("version") != call.get("version"):
                    continue
                candidates.append((provider, endpoint, "interface-group-version"))
            output.extend(_edges_for_candidates(
                caller, call, candidates, protocol="dubbo",
                operation_key="|".join((call.get("interface", ""), call.get("group", ""), call.get("version", ""))),
                caller_symbol=call.get("symbol", ""), target=call.get("interface", ""),
                callee_symbol=lambda item: item.get("symbol", ""),
                rule=lambda _extra: "dubbo-interface-group-version",
                confidence=lambda _extra: "high" if call.get("group") or call.get("version") else "medium",
                single_status=lambda _extra: (
                    "confirmed" if call.get("group") or call.get("version") else "candidate"
                ),
            ))

        for call in analysis.get("message_endpoints", []):
            if call.get("direction") != "producer":
                continue
            candidates = [
                (provider, endpoint, "destination")
                for provider, endpoint in message_consumers
                if provider["id"] != caller["id"] and
                endpoint.get("broker") == call.get("broker") and
                endpoint.get("destination") == call.get("destination")
            ]
            output.extend(_edges_for_candidates(
                caller, call, candidates, protocol=call.get("broker", "message"),
                operation_key=call.get("destination", ""),
                caller_symbol=call.get("handler", ""), target=call.get("destination", ""),
                callee_symbol=lambda item: item.get("handler", ""),
                rule=lambda _extra: "message-destination",
                confidence=lambda _extra: "medium",
                single_status=lambda _extra: "confirmed",
                multiple_status="confirmed",
            ))
    unique: dict[str, dict[str, Any]] = {}
    for item in output:
        unique.setdefault(item["edge_key"], item)
    return sorted(unique.values(), key=lambda item: (
        item["caller_repository_id"], item["protocol"], item["operation_key"],
        item["callee_repository_id"] or 0, item["callee_symbol"] or "",
    ))


def _edges_for_candidates(
    caller: dict[str, Any], call: dict[str, Any], candidates: list[tuple], *,
    protocol: str, operation_key: str, caller_symbol: str, target: str,
    callee_symbol, rule, confidence,
    single_status=lambda _extra: "confirmed", multiple_status: str = "ambiguous",
) -> list[dict[str, Any]]:
    if not candidates:
        return [_edge(
            caller, None, protocol=protocol, operation_key=operation_key,
            caller_symbol=caller_symbol, callee_symbol=None, target=target,
            status="unresolved", rule=f"{protocol}-no-match", confidence="none",
            caller_evidence=_evidence(call), callee_evidence=None,
        )]
    status = single_status(candidates[0][2]) if len(candidates) == 1 else multiple_status
    return [_edge(
        caller, provider, protocol=protocol, operation_key=operation_key,
        caller_symbol=caller_symbol, callee_symbol=callee_symbol(endpoint),
        target=target, status=status, rule=rule(extra),
        confidence=confidence(extra) if status in {"confirmed", "candidate"} else "low",
        caller_evidence=_evidence(call), callee_evidence=_evidence(endpoint),
    ) for provider, endpoint, extra in candidates]


async def ensure_cross_repository_schema(connection) -> None:
    await connection.execute("""
        CREATE TABLE IF NOT EXISTS cross_repository_calls (
            id BIGSERIAL PRIMARY KEY,
            edge_key TEXT NOT NULL UNIQUE,
            caller_repository_id BIGINT NOT NULL REFERENCES repositories(id),
            caller_snapshot_id BIGINT NOT NULL REFERENCES knowledge_snapshots(id) ON DELETE CASCADE,
            callee_repository_id BIGINT REFERENCES repositories(id),
            callee_snapshot_id BIGINT REFERENCES knowledge_snapshots(id) ON DELETE CASCADE,
            protocol TEXT NOT NULL,
            operation_key TEXT NOT NULL,
            caller_symbol TEXT NOT NULL,
            callee_symbol TEXT,
            target TEXT NOT NULL,
            match_status TEXT NOT NULL CHECK (match_status IN ('confirmed', 'candidate', 'ambiguous', 'unresolved')),
            match_rule TEXT NOT NULL,
            confidence TEXT NOT NULL CHECK (confidence IN ('high', 'medium', 'low', 'none')),
            caller_evidence JSONB NOT NULL,
            callee_evidence JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    await connection.execute("""
        CREATE INDEX IF NOT EXISTS cross_repository_calls_caller_idx
        ON cross_repository_calls (caller_repository_id, match_status)
    """)
    await connection.execute("""
        CREATE INDEX IF NOT EXISTS cross_repository_calls_callee_idx
        ON cross_repository_calls (callee_repository_id, match_status)
    """)


async def refresh_cross_repository_calls(connection, changed_repository_id: int) -> dict[str, int]:
    # Serialize graph refreshes while allowing repository analysis itself to remain concurrent.
    # The lock is transaction-scoped and guarantees the last publisher sees earlier commits.
    await connection.execute("SELECT pg_advisory_xact_lock(8675309)")
    rows = await connection.fetch("""
        SELECT r.id, r.name, s.id AS snapshot_id, s.commit_id, t.profile
        FROM repositories r
        JOIN knowledge_snapshots s ON s.repository_id = r.id AND s.status = 'published'
        JOIN scan_tasks t ON t.id = s.task_id
    """)
    repositories = [dict(row) for row in rows]
    desired = resolve_cross_repository_calls(repositories)
    old_callers = await connection.fetch("""
        SELECT DISTINCT caller_repository_id FROM cross_repository_calls
        WHERE callee_repository_id = $1
    """, changed_repository_id)
    impacted = {changed_repository_id, *(row["caller_repository_id"] for row in old_callers)}
    impacted.update(
        edge["caller_repository_id"] for edge in desired
        if edge["callee_repository_id"] == changed_repository_id
    )
    await connection.execute(
        "DELETE FROM cross_repository_calls WHERE caller_repository_id = ANY($1::bigint[])",
        list(impacted),
    )
    selected = [edge for edge in desired if edge["caller_repository_id"] in impacted]
    if selected:
        await connection.executemany("""
            INSERT INTO cross_repository_calls (
                edge_key, caller_repository_id, caller_snapshot_id,
                callee_repository_id, callee_snapshot_id, protocol, operation_key,
                caller_symbol, callee_symbol, target, match_status, match_rule,
                confidence, caller_evidence, callee_evidence
            ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14::jsonb,$15::jsonb)
        """, [(
            edge["edge_key"], edge["caller_repository_id"], edge["caller_snapshot_id"],
            edge["callee_repository_id"], edge["callee_snapshot_id"], edge["protocol"],
            edge["operation_key"], edge["caller_symbol"], edge["callee_symbol"],
            edge["target"], edge["match_status"], edge["match_rule"],
            edge["confidence"], json.dumps(edge["caller_evidence"], ensure_ascii=False),
            json.dumps(edge["callee_evidence"], ensure_ascii=False),
        ) for edge in selected])
    return {"impacted_repositories": len(impacted), "written_edges": len(selected)}


async def list_cross_repository_calls(
    connection, repository_id: int | None, status: str | None,
    page_size: int, offset: int,
) -> list[dict[str, Any]]:
    rows = await connection.fetch("""
        SELECT c.*, caller.name AS caller_repository_name,
               caller.ssh_url AS caller_repository_ssh_url,
               callee.name AS callee_repository_name,
               callee.ssh_url AS callee_repository_ssh_url,
               caller_snapshot.commit_id AS caller_commit,
               callee_snapshot.commit_id AS callee_commit
        FROM cross_repository_calls c
        JOIN repositories caller ON caller.id = c.caller_repository_id
        LEFT JOIN repositories callee ON callee.id = c.callee_repository_id
        JOIN knowledge_snapshots caller_snapshot ON caller_snapshot.id = c.caller_snapshot_id
        LEFT JOIN knowledge_snapshots callee_snapshot ON callee_snapshot.id = c.callee_snapshot_id
        WHERE ($1::bigint IS NULL OR c.caller_repository_id = $1 OR c.callee_repository_id = $1)
          AND ($2::text IS NULL OR c.match_status = $2)
        ORDER BY c.id DESC LIMIT $3 OFFSET $4
    """, repository_id, status, page_size, offset)
    output = [dict(row) for row in rows]
    for item in output:
        item["caller_repository_display_name"] = repository_name_from_ssh(
            item.get("caller_repository_ssh_url"), item["caller_repository_name"]
        )
        item["callee_repository_display_name"] = (
            repository_name_from_ssh(
                item.get("callee_repository_ssh_url"),
                item.get("callee_repository_name") or "未解析",
            ) if item.get("callee_repository_name") else None
        )
        for field in ("caller_evidence", "callee_evidence"):
            if isinstance(item[field], str):
                item[field] = json.loads(item[field])
    return output


async def cross_repository_call_counts(
    connection, repository_id: int | None, status: str | None,
) -> dict[str, int]:
    row = await connection.fetchrow("""
        SELECT count(*) AS total,
               count(*) FILTER (WHERE match_status = 'confirmed') AS confirmed,
               count(*) FILTER (WHERE match_status = 'candidate') AS candidate,
               count(*) FILTER (WHERE match_status = 'ambiguous') AS ambiguous,
               count(*) FILTER (WHERE match_status = 'unresolved') AS unresolved
        FROM cross_repository_calls
        WHERE ($1::bigint IS NULL OR caller_repository_id = $1 OR callee_repository_id = $1)
          AND ($2::text IS NULL OR match_status = $2)
    """, repository_id, status)
    return dict(row)
