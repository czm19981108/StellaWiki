"""Read models and low-sensitivity model telemetry for the M5 portal."""

from __future__ import annotations

import json
from typing import Any

from stellawiki.repository_tasks import repository_name_from_ssh


def _json_value(value: Any, default: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return default
    return value if value is not None else default


async def ensure_portal_schema(connection) -> None:
    await connection.execute("""
        CREATE TABLE IF NOT EXISTS model_calls (
            id BIGSERIAL PRIMARY KEY,
            task_id BIGINT REFERENCES scan_tasks(id) ON DELETE SET NULL,
            repository_id BIGINT REFERENCES repositories(id) ON DELETE SET NULL,
            trace_id TEXT NOT NULL,
            phase TEXT NOT NULL,
            request_kind TEXT NOT NULL CHECK (request_kind IN ('chat', 'embedding')),
            model TEXT NOT NULL,
            batch_size INTEGER NOT NULL,
            input_items INTEGER NOT NULL,
            input_characters INTEGER NOT NULL,
            output_characters INTEGER,
            reasoning_characters INTEGER,
            usage_source TEXT,
            input_tokens INTEGER,
            output_tokens INTEGER,
            max_output_tokens INTEGER,
            finish_reason TEXT,
            truncated BOOLEAN NOT NULL DEFAULT false,
            duration_ms INTEGER NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('succeeded', 'failed')),
            error_type TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    await connection.execute(
        "ALTER TABLE model_calls ADD COLUMN IF NOT EXISTS max_output_tokens INTEGER"
    )
    await connection.execute(
        "ALTER TABLE model_calls ADD COLUMN IF NOT EXISTS finish_reason TEXT"
    )
    await connection.execute(
        "ALTER TABLE model_calls ADD COLUMN IF NOT EXISTS truncated BOOLEAN NOT NULL DEFAULT false"
    )
    await connection.execute("ALTER TABLE model_calls ADD COLUMN IF NOT EXISTS output_characters INTEGER")
    await connection.execute("ALTER TABLE model_calls ADD COLUMN IF NOT EXISTS reasoning_characters INTEGER")
    await connection.execute("ALTER TABLE model_calls ADD COLUMN IF NOT EXISTS usage_source TEXT")
    await connection.execute("""
        CREATE INDEX IF NOT EXISTS model_calls_task_created_idx
        ON model_calls (task_id, created_at)
    """)
    await connection.execute("""
        CREATE INDEX IF NOT EXISTS model_calls_repository_created_idx
        ON model_calls (repository_id, created_at)
    """)


async def record_model_call(connection, *, task_id: int | None,
                            repository_id: int | None, trace_id: str,
                            event: dict[str, Any]) -> None:
    await connection.execute("""
        INSERT INTO model_calls (
            task_id, repository_id, trace_id, phase, request_kind, model,
            batch_size, input_items, input_characters, output_characters,
            reasoning_characters, usage_source, input_tokens,
            output_tokens, max_output_tokens, finish_reason, truncated,
            duration_ms, status, error_type
        ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12,
                  $13, $14, $15, $16, $17, $18, $19, $20)
    """, task_id, repository_id, trace_id, event["phase"], event["request_kind"],
         event["model"], event["batch_size"], event["input_items"],
         event["input_characters"], event.get("output_characters"),
         event.get("reasoning_characters"), event.get("usage_source"),
         event.get("input_tokens"),
         event.get("output_tokens"), event.get("max_output_tokens"),
         event.get("finish_reason"), bool(event.get("truncated")),
         event["duration_ms"], event["status"], event.get("error_type"))


async def list_repositories(
    connection, page_size: int, offset: int, query: str | None = None,
    sort: str = "recent",
) -> list[dict]:
    order_by = (
        "t.updated_at DESC NULLS LAST, r.updated_at DESC, r.name, r.id"
        if sort == "recent" else "r.name, r.id"
    )
    rows = await connection.fetch(f"""
        SELECT r.id, r.name, r.ssh_url, r.default_branch, r.last_commit, r.updated_at,
               t.id AS latest_task_id, t.status AS latest_task_status,
               t.updated_at AS latest_task_at, t.error_summary, t.scan_mode,
               t.reuse_stats,
               s.id AS snapshot_id, s.document_count, s.published_at,
               COALESCE(k.kinds, '{{}}'::jsonb) AS document_kinds
        FROM repositories r
        LEFT JOIN LATERAL (
            SELECT id, status, updated_at, error_summary, scan_mode, reuse_stats
            FROM scan_tasks WHERE repository_id = r.id
            ORDER BY id DESC LIMIT 1
        ) t ON true
        LEFT JOIN knowledge_snapshots s
          ON s.repository_id = r.id AND s.status = 'published'
        LEFT JOIN LATERAL (
            SELECT jsonb_object_agg(kind, count) AS kinds
            FROM (
                SELECT kind, count(*) AS count
                FROM knowledge_documents
                WHERE snapshot_id = s.id GROUP BY kind
            ) grouped
        ) k ON true
        WHERE ($3::text IS NULL OR r.name ILIKE '%' || $3 || '%'
               OR r.ssh_url ILIKE '%' || $3 || '%')
        ORDER BY {order_by}
        LIMIT $1 OFFSET $2
    """, page_size, offset, query)
    output = [dict(row) for row in rows]
    for item in output:
        item["display_name"] = repository_name_from_ssh(
            item.get("ssh_url"), item["name"]
        )
        item["document_kinds"] = _json_value(item["document_kinds"], {})
        item["reuse_stats"] = _json_value(item["reuse_stats"], {})
    return output


async def repository_count(connection, query: str | None = None) -> int:
    return await connection.fetchval("""
        SELECT count(*) FROM repositories
        WHERE ($1::text IS NULL OR name ILIKE '%' || $1 || '%'
               OR ssh_url ILIKE '%' || $1 || '%')
    """, query)


async def repository_detail(
    connection, repository_id: int, kind: str | None, page_size: int, offset: int,
    requested_id: int | None = None,
    requested_stable_key: str | None = None,
) -> dict | None:
    row = await connection.fetchrow("""
        SELECT r.id, r.name, r.ssh_url, r.default_branch, r.last_commit, r.updated_at,
               s.id AS snapshot_id, s.task_id, s.commit_id, s.parser_version,
               s.generator_model, s.embedding_model, s.checksum,
               s.document_count, s.build_stats, s.published_at, t.profile,
               COALESCE(k.kinds, '{}'::jsonb) AS document_kinds,
               wp.content AS wiki_navigation
        FROM repositories r
        LEFT JOIN knowledge_snapshots s
          ON s.repository_id = r.id AND s.status = 'published'
        LEFT JOIN scan_tasks t ON t.id = s.task_id
        LEFT JOIN LATERAL (
            SELECT jsonb_object_agg(kind, count) AS kinds
            FROM (
                SELECT kind, count(*) AS count
                FROM knowledge_documents
                WHERE snapshot_id = s.id GROUP BY kind
            ) grouped
        ) k ON true
        LEFT JOIN LATERAL (
            SELECT content FROM knowledge_documents
            WHERE snapshot_id = s.id AND kind = 'wiki-plan'
            ORDER BY id LIMIT 1
        ) wp ON true
        WHERE r.id = $1
    """, repository_id)
    if row is None:
        return None
    documents = []
    documents_total = 0
    documents_page = 1
    if row["snapshot_id"] is not None:
        if kind == "business-fact":
            if requested_id is not None:
                target = await connection.fetchrow("""
                    SELECT path, line_start, id FROM business_facts
                    WHERE snapshot_id = $1 AND id = $2
                """, row["snapshot_id"], requested_id)
                if target is not None:
                    rank = await connection.fetchval("""
                        SELECT count(*) FROM business_facts
                        WHERE snapshot_id = $1
                          AND (path, line_start, id) < ($2, $3, $4)
                    """, row["snapshot_id"], target["path"],
                        target["line_start"], target["id"])
                    offset = (rank // page_size) * page_size
            documents_total = await connection.fetchval(
                "SELECT count(*) FROM business_facts WHERE snapshot_id = $1",
                row["snapshot_id"],
            )
            total_pages = max(1, (documents_total + page_size - 1) // page_size)
            documents_page = min((offset // page_size) + 1, total_pages)
            fact_rows = await connection.fetch("""
                SELECT id, stable_key, fact_type, source_type, module,
                       content, path, line_start, line_end, process_group
                FROM business_facts WHERE snapshot_id = $1
                ORDER BY path, line_start, id LIMIT $2 OFFSET $3
            """, row["snapshot_id"], page_size, (documents_page - 1) * page_size)
            documents = [{
                "id": fact["id"], "kind": "business-fact",
                "stable_key": fact["stable_key"],
                "title": f"{fact['fact_type']} · {fact['path']}:{fact['line_start']}",
                "content": fact["content"], "source_type": fact["source_type"],
                "module": fact["module"], "process_group": fact["process_group"],
                "evidence": [{"path": fact["path"],
                              "line_start": fact["line_start"],
                              "line_end": fact["line_end"]}], "references": [],
            } for fact in fact_rows]
        else:
            if (requested_id is not None or requested_stable_key is not None) and kind is not None:
                target = await connection.fetchrow("""
                    SELECT stable_key FROM knowledge_documents
                    WHERE snapshot_id = $1 AND kind = $2
                      AND (($3::bigint IS NOT NULL AND id = $3)
                           OR ($4::text IS NOT NULL AND stable_key = $4))
                """, row["snapshot_id"], kind, requested_id,
                       requested_stable_key)
                if target is not None:
                    rank = await connection.fetchval("""
                        SELECT count(*) FROM knowledge_documents
                        WHERE snapshot_id = $1 AND kind = $2 AND stable_key < $3
                    """, row["snapshot_id"], kind, target["stable_key"])
                    offset = (rank // page_size) * page_size
            documents_total = await connection.fetchval("""
            SELECT count(*) FROM knowledge_documents
            WHERE snapshot_id = $1 AND ($2::text IS NULL OR kind = $2)
        """, row["snapshot_id"], kind)
            total_pages = max(1, (documents_total + page_size - 1) // page_size)
            documents_page = min((offset // page_size) + 1, total_pages)
            effective_offset = (documents_page - 1) * page_size
            document_rows = await connection.fetch("""
            SELECT id, kind, stable_key, title, content, evidence, fact_references
            FROM knowledge_documents
            WHERE snapshot_id = $1 AND ($2::text IS NULL OR kind = $2)
            ORDER BY kind, stable_key
            LIMIT $3 OFFSET $4
        """, row["snapshot_id"], kind, page_size, effective_offset)
            documents = [dict(document) for document in document_rows]
            for document in documents:
                document["evidence"] = _json_value(document["evidence"], [])
                document["references"] = _json_value(document.pop("fact_references"), [])
    result = dict(row)
    result["display_name"] = repository_name_from_ssh(
        result.get("ssh_url"), result["name"]
    )
    profile = result.pop("profile", None)
    result["profile"] = _json_value(profile, {})
    result["build_stats"] = _json_value(result.get("build_stats"), {})
    result["document_kinds"] = _json_value(result.get("document_kinds"), {})
    if result["snapshot_id"] is not None:
        result["document_kinds"]["business-fact"] = await connection.fetchval(
            "SELECT count(*) FROM business_facts WHERE snapshot_id = $1",
            result["snapshot_id"],
        )
    result["wiki_navigation"] = _json_value(result.get("wiki_navigation"), {})
    if documents and result["snapshot_id"] is not None:
        keys = [document["stable_key"] for document in documents]
        link_rows = await connection.fetch("""
            SELECT l.business_key, l.technical_key, l.relation_kind, l.via_fact_key,
                   l.business_evidence, l.technical_evidence,
                   bd.id AS business_document_id, bd.kind AS business_document_kind,
                   bd.title AS business_document_title,
                   bf.id AS business_fact_id, bf.fact_type AS business_fact_type,
                   bf.path AS business_fact_path, bf.line_start AS business_fact_line,
                   td.id AS technical_document_id, td.kind AS technical_document_kind,
                   td.title AS technical_document_title
            FROM business_technical_links l
            LEFT JOIN business_facts bf ON bf.snapshot_id = l.snapshot_id
                AND bf.stable_key = l.business_key
            LEFT JOIN knowledge_documents bd ON bd.snapshot_id = l.snapshot_id
                AND bd.stable_key = l.business_key
            JOIN knowledge_documents td ON td.snapshot_id = l.snapshot_id
                AND td.stable_key = l.technical_key
            WHERE l.snapshot_id = $1
              AND (l.business_key = ANY($2::text[]) OR l.technical_key = ANY($2::text[]))
            ORDER BY l.business_key, l.technical_key
        """, result["snapshot_id"], keys)
        by_key: dict[str, list[dict]] = {key: [] for key in keys}
        for link in link_rows:
            business_kind = link["business_document_kind"] or "business-fact"
            business_id = link["business_document_id"] or link["business_fact_id"]
            business_title = link["business_document_title"] or (
                f"{link['business_fact_type']} · {link['business_fact_path']}:{link['business_fact_line']}"
            )
            pair = {
                "relation_kind": link["relation_kind"],
                "via_fact_key": link["via_fact_key"],
                "business_evidence": _json_value(link["business_evidence"], {}),
                "technical_evidence": _json_value(link["technical_evidence"], {}),
            }
            if link["business_key"] in by_key:
                by_key[link["business_key"]].append({
                    **pair, "target_id": link["technical_document_id"],
                    "target_kind": link["technical_document_kind"],
                    "target_title": link["technical_document_title"],
                    "target_key": link["technical_key"],
                })
            if link["technical_key"] in by_key and business_id is not None:
                by_key[link["technical_key"]].append({
                    **pair, "target_id": business_id,
                    "target_kind": business_kind,
                    "target_title": business_title,
                    "target_key": link["business_key"],
                })
        for document in documents:
            document["related"] = by_key[document["stable_key"]]
        fact_keys = sorted({key for document in documents for key in (
            [document["stable_key"]] if document["kind"] == "business-fact" else
            [ref.get("stable_key") for ref in document.get("references", [])
             if ref.get("kind") == "business-fact"]
        ) if key})
        aliases_by_fact: dict[str, list[dict]] = {}
        if fact_keys:
            alias_rows = await connection.fetch("""
                SELECT term, alias, fact_key, path, line_start
                FROM business_aliases WHERE snapshot_id = $1
                  AND fact_key = ANY($2::text[])
                ORDER BY term, alias
            """, result["snapshot_id"], fact_keys)
            for alias in alias_rows:
                aliases_by_fact.setdefault(alias["fact_key"], []).append(dict(alias))
        for document in documents:
            relevant = [document["stable_key"]] if document["kind"] == "business-fact" else [
                ref.get("stable_key") for ref in document.get("references", [])
                if ref.get("kind") == "business-fact"
            ]
            document["aliases"] = [alias for key in relevant
                                   for alias in aliases_by_fact.get(key, [])]
    result["documents"] = documents
    result["documents_total"] = documents_total
    result["documents_page"] = documents_page
    return result


async def list_tasks(connection, page_size: int, offset: int) -> list[dict]:
    rows = await connection.fetch("""
        SELECT t.id, t.status, t.attempts, t.max_attempts, t.branch,
               t.commit_id, t.error_summary, t.heartbeat_at, t.created_at,
               t.started_at, t.updated_at,
               CASE WHEN t.started_at IS NULL THEN NULL
                    ELSE EXTRACT(EPOCH FROM (t.updated_at - t.started_at))::bigint
               END AS duration_seconds,
               t.scan_mode, t.reuse_stats, t.reused_snapshot_id, t.scan_progress,
               r.id AS repository_id, r.name AS repository_name,
               r.ssh_url AS repository_ssh_url,
               COALESCE(s.id, t.reused_snapshot_id) AS snapshot_id,
               CASE WHEN t.reused_snapshot_id IS NOT NULL THEN 'reused'
                    ELSE s.status END AS snapshot_status
        FROM scan_tasks t
        JOIN repositories r ON r.id = t.repository_id
        LEFT JOIN knowledge_snapshots s ON s.task_id = t.id
        ORDER BY t.id DESC LIMIT $1 OFFSET $2
    """, page_size, offset)
    output = [dict(row) for row in rows]
    for item in output:
        item["repository_display_name"] = repository_name_from_ssh(
            item.get("repository_ssh_url"), item.get("repository_name") or "未知仓库"
        )
        item["reuse_stats"] = _json_value(item["reuse_stats"], {})
        item["scan_progress"] = _json_value(item.get("scan_progress"), {})
    return output


async def task_counts(connection) -> dict:
    row = await connection.fetchrow("""
        SELECT count(*) AS total,
               count(*) FILTER (WHERE status = 'succeeded') AS succeeded,
               count(*) FILTER (WHERE status = 'failed') AS failed,
               count(*) FILTER (WHERE status = 'running') AS running,
               count(*) FILTER (WHERE status = 'queued') AS queued
        FROM scan_tasks
    """)
    return dict(row)


async def model_call_report(connection, page_size: int, offset: int) -> dict:
    totals = await connection.fetchrow("""
        SELECT count(*) AS calls,
               count(*) FILTER (WHERE status = 'failed') AS failed,
               count(*) FILTER (WHERE truncated) AS truncated,
               COALESCE(sum(input_items), 0) AS input_items,
               COALESCE(sum(input_tokens), 0) AS input_tokens,
               COALESCE(sum(output_tokens), 0) AS output_tokens,
               COALESCE(round(avg(duration_ms)), 0) AS average_duration_ms,
               COALESCE(round(percentile_cont(0.95) WITHIN GROUP
                   (ORDER BY duration_ms)), 0) AS p95_duration_ms
        FROM model_calls
    """)
    group_rows = await connection.fetch("""
        SELECT phase, request_kind, model, status, count(*) AS calls,
               count(*) FILTER (WHERE truncated) AS truncated,
               COALESCE(sum(input_items), 0) AS input_items,
               COALESCE(round(avg(duration_ms)), 0) AS average_duration_ms,
               COALESCE(max(duration_ms), 0) AS maximum_duration_ms
        FROM model_calls
        GROUP BY phase, request_kind, model, status
        ORDER BY phase, model, status
    """)
    recent_rows = await connection.fetch("""
        SELECT c.id, c.task_id, c.repository_id, r.name AS repository_name,
               r.ssh_url AS repository_ssh_url,
               c.trace_id, c.phase, c.request_kind, c.model, c.batch_size,
               c.input_items, c.input_characters, c.output_characters,
               c.reasoning_characters, c.usage_source, c.input_tokens,
                c.output_tokens, c.max_output_tokens, c.finish_reason,
                c.truncated, c.duration_ms, c.status, c.error_type,
               c.created_at
        FROM model_calls c
        LEFT JOIN repositories r ON r.id = c.repository_id
        ORDER BY c.id DESC LIMIT $1 OFFSET $2
    """, page_size, offset)
    recent = [dict(row) for row in recent_rows]
    for item in recent:
        item["repository_display_name"] = repository_name_from_ssh(
            item.get("repository_ssh_url"), item.get("repository_name") or "在线检索"
        )
    return {
        "totals": dict(totals),
        "groups": [dict(row) for row in group_rows],
        "recent": recent,
    }


async def model_call_count(connection) -> int:
    return await connection.fetchval("SELECT count(*) FROM model_calls")
