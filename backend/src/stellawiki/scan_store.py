"""PostgreSQL state for M2 repository scan tasks."""

from __future__ import annotations

import os
import json
import re

from stellawiki.knowledge import KnowledgeDocument
from stellawiki.business_facts import BUSINESS_FACT_VERSION, BusinessFact
from stellawiki.business_knowledge import BUSINESS_KNOWLEDGE_VERSION
from stellawiki.business_links import BUSINESS_LINK_VERSION, BusinessAlias, BusinessTechnicalLink
from stellawiki.business_process import BUSINESS_PROCESS_VERSION
from stellawiki.repository_tasks import RepositorySpec


class DuplicateDocumentKeyError(RuntimeError):
    """A snapshot contains repeated stable keys before database publication."""


def postgres_kwargs() -> dict:
    password = os.getenv("POSTGRES_PASSWORD")
    if not password:
        raise RuntimeError("missing environment variable: POSTGRES_PASSWORD")
    return dict(host=os.getenv("POSTGRES_HOST", "12.103.47.194"),
                port=int(os.getenv("POSTGRES_PORT", "5432")),
                user=os.getenv("POSTGRES_USER", "stellawiki"),
                password=password, database=os.getenv("POSTGRES_DB", "stellawiki"),
                timeout=5)


async def connect_postgres():
    import asyncpg

    return await asyncpg.connect(**postgres_kwargs())


async def ensure_schema(connection) -> None:
    await connection.execute("""
        CREATE TABLE IF NOT EXISTS repositories (
            id BIGSERIAL PRIMARY KEY,
            name TEXT NOT NULL,
            ssh_url TEXT NOT NULL UNIQUE,
            default_branch TEXT,
            last_commit TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    await connection.execute("""
        CREATE TABLE IF NOT EXISTS scan_tasks (
            id BIGSERIAL PRIMARY KEY,
            repository_id BIGINT NOT NULL REFERENCES repositories(id),
            status TEXT NOT NULL DEFAULT 'queued'
                CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
            attempts INTEGER NOT NULL DEFAULT 0,
            max_attempts INTEGER NOT NULL DEFAULT 3,
            lease_until TIMESTAMPTZ,
            heartbeat_at TIMESTAMPTZ,
            last_enqueued_at TIMESTAMPTZ,
            error_summary TEXT,
            branch TEXT,
            commit_id TEXT,
            profile JSONB,
            started_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    await connection.execute("""
        CREATE INDEX IF NOT EXISTS scan_tasks_pending_idx
        ON scan_tasks (status, last_enqueued_at)
    """)
    await connection.execute("ALTER TABLE scan_tasks ADD COLUMN IF NOT EXISTS scan_mode TEXT")
    await connection.execute(
        "ALTER TABLE scan_tasks ADD COLUMN IF NOT EXISTS started_at TIMESTAMPTZ"
    )
    await connection.execute(
        "ALTER TABLE scan_tasks ADD COLUMN IF NOT EXISTS reuse_stats JSONB NOT NULL DEFAULT '{}'::jsonb"
    )
    await connection.execute(
        "ALTER TABLE scan_tasks ADD COLUMN IF NOT EXISTS reused_snapshot_id BIGINT"
    )
    await connection.execute(
        "ALTER TABLE scan_tasks ADD COLUMN IF NOT EXISTS scan_progress JSONB NOT NULL DEFAULT '{}'::jsonb"
    )


async def ensure_knowledge_schema(connection, dimensions: int) -> None:
    if dimensions < 1 or dimensions > 4096:
        raise ValueError("embedding dimensions must be between 1 and 4096")
    await connection.execute("CREATE EXTENSION IF NOT EXISTS vector")
    await connection.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    await connection.execute("""
        CREATE TABLE IF NOT EXISTS knowledge_snapshots (
            id BIGSERIAL PRIMARY KEY,
            task_id BIGINT NOT NULL UNIQUE REFERENCES scan_tasks(id),
            repository_id BIGINT NOT NULL REFERENCES repositories(id),
            commit_id TEXT NOT NULL,
            parser_version TEXT NOT NULL,
            generator_model TEXT NOT NULL,
            embedding_model TEXT NOT NULL,
            embedding_dimensions INTEGER NOT NULL,
            checksum TEXT NOT NULL,
            document_count INTEGER NOT NULL,
            build_stats JSONB NOT NULL DEFAULT '{}'::jsonb,
            status TEXT NOT NULL CHECK (status IN ('building', 'published', 'archived')),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            published_at TIMESTAMPTZ
        )
    """)
    await connection.execute(
        "ALTER TABLE knowledge_snapshots ADD COLUMN IF NOT EXISTS build_stats JSONB NOT NULL DEFAULT '{}'::jsonb"
    )
    await connection.execute(
        "ALTER TABLE knowledge_snapshots ADD COLUMN IF NOT EXISTS business_fact_version TEXT"
    )
    await connection.execute(
        "ALTER TABLE knowledge_snapshots ADD COLUMN IF NOT EXISTS business_knowledge_version TEXT"
    )
    await connection.execute(
        "ALTER TABLE knowledge_snapshots ADD COLUMN IF NOT EXISTS business_generation_status TEXT"
    )
    await connection.execute(
        "ALTER TABLE knowledge_snapshots ADD COLUMN IF NOT EXISTS business_link_version TEXT"
    )
    await connection.execute(
        "ALTER TABLE knowledge_snapshots ADD COLUMN IF NOT EXISTS business_process_version TEXT"
    )
    await connection.execute(f"""
        CREATE TABLE IF NOT EXISTS knowledge_documents (
            id BIGSERIAL PRIMARY KEY,
            snapshot_id BIGINT NOT NULL REFERENCES knowledge_snapshots(id) ON DELETE CASCADE,
            kind TEXT NOT NULL,
            stable_key TEXT NOT NULL,
            title TEXT NOT NULL,
            content TEXT NOT NULL,
            evidence JSONB NOT NULL DEFAULT '[]'::jsonb,
            fact_references JSONB NOT NULL DEFAULT '[]'::jsonb,
            embedding vector({dimensions}) NOT NULL,
            source_hash TEXT,
            embedding_hash TEXT,
            UNIQUE (snapshot_id, stable_key)
        )
    """)
    await connection.execute(
        "ALTER TABLE knowledge_documents ADD COLUMN IF NOT EXISTS source_hash TEXT"
    )
    await connection.execute(
        "ALTER TABLE knowledge_documents ADD COLUMN IF NOT EXISTS embedding_hash TEXT"
    )
    await connection.execute(
        "ALTER TABLE knowledge_documents ADD COLUMN IF NOT EXISTS fact_references JSONB NOT NULL DEFAULT '[]'::jsonb"
    )
    await connection.execute("ALTER TABLE knowledge_documents ALTER COLUMN embedding DROP NOT NULL")
    await connection.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS knowledge_one_published_idx
        ON knowledge_snapshots (repository_id) WHERE status = 'published'
    """)
    await connection.execute("""
        CREATE TABLE IF NOT EXISTS business_facts (
            id BIGSERIAL PRIMARY KEY,
            snapshot_id BIGINT NOT NULL REFERENCES knowledge_snapshots(id) ON DELETE CASCADE,
            stable_key TEXT NOT NULL,
            fact_type TEXT NOT NULL,
            source_type TEXT NOT NULL,
            module TEXT NOT NULL,
            content TEXT NOT NULL,
            path TEXT NOT NULL,
            line_start INTEGER NOT NULL,
            line_end INTEGER NOT NULL,
            process_group TEXT NOT NULL DEFAULT '',
            UNIQUE (snapshot_id, stable_key)
        )
    """)
    await connection.execute(
        "ALTER TABLE business_facts ADD COLUMN IF NOT EXISTS process_group TEXT NOT NULL DEFAULT ''"
    )
    await connection.execute("""
        CREATE INDEX IF NOT EXISTS business_facts_snapshot_idx
        ON business_facts (snapshot_id, path, line_start)
    """)
    await connection.execute("""
        CREATE INDEX IF NOT EXISTS business_facts_content_idx
        ON business_facts USING gin (content gin_trgm_ops)
    """)
    await connection.execute("""
        CREATE TABLE IF NOT EXISTS business_technical_links (
            snapshot_id BIGINT NOT NULL REFERENCES knowledge_snapshots(id) ON DELETE CASCADE,
            business_key TEXT NOT NULL,
            technical_key TEXT NOT NULL,
            relation_kind TEXT NOT NULL,
            via_fact_key TEXT NOT NULL,
            business_evidence JSONB NOT NULL,
            technical_evidence JSONB NOT NULL,
            PRIMARY KEY (snapshot_id, business_key, technical_key)
        )
    """)
    await connection.execute("""
        CREATE INDEX IF NOT EXISTS business_technical_links_technical_idx
        ON business_technical_links (snapshot_id, technical_key)
    """)
    await connection.execute("""
        CREATE TABLE IF NOT EXISTS business_aliases (
            snapshot_id BIGINT NOT NULL REFERENCES knowledge_snapshots(id) ON DELETE CASCADE,
            term TEXT NOT NULL,
            alias TEXT NOT NULL,
            fact_key TEXT NOT NULL,
            path TEXT NOT NULL,
            line_start INTEGER NOT NULL,
            PRIMARY KEY (snapshot_id, term, alias, fact_key)
        )
    """)
    await connection.execute("""
        CREATE INDEX IF NOT EXISTS business_aliases_fact_idx
        ON business_aliases (snapshot_id, fact_key)
    """)
    await connection.execute("""
        CREATE INDEX IF NOT EXISTS knowledge_documents_text_idx
        ON knowledge_documents USING gin ((title || ' ' || content) gin_trgm_ops)
    """)
    # pgvector HNSW indexes on vector support at most 2000 dimensions.
    if dimensions <= 2000:
        await connection.execute("""
            CREATE INDEX IF NOT EXISTS knowledge_documents_embedding_idx
            ON knowledge_documents USING hnsw (embedding vector_cosine_ops)
        """)
    from stellawiki.cross_repository import ensure_cross_repository_schema
    await ensure_cross_repository_schema(connection)


def _vector_literal(vector: list[float]) -> str:
    return "[" + ",".join(format(float(value), ".9g") for value in vector) + "]"


def _vector_values(value) -> list[float]:
    if isinstance(value, str):
        value = json.loads(value)
    return [float(item) for item in value]


async def find_unchanged_snapshot(
    connection, repository_id: int, commit: str, parser_version: str,
    generator_model: str, embedding_model: str, embedding_dimensions: int,
):
    return await connection.fetchrow("""
        SELECT s.id AS snapshot_id, s.document_count, s.business_fact_version,
               t.profile
        FROM knowledge_snapshots s
        JOIN scan_tasks t ON t.id = s.task_id
        WHERE s.repository_id = $1 AND s.commit_id = $2
          AND s.parser_version = $3 AND s.generator_model = $4
          AND s.embedding_model = $5 AND s.embedding_dimensions = $6
          AND s.status = 'published'
          AND s.business_knowledge_version = $7
          AND s.business_link_version = $8
          AND s.business_process_version = $9
          AND s.business_fact_version = $10
          AND s.business_generation_status = 'complete'
          AND COALESCE(s.build_stats->'degraded_reasons', '[]'::jsonb) = '[]'::jsonb
          AND s.document_count > 0
          AND s.document_count = (
              SELECT count(*) FROM knowledge_documents d
              WHERE d.snapshot_id = s.id AND d.source_hash IS NOT NULL
                AND d.embedding_hash IS NOT NULL
          )
        LIMIT 1
    """, repository_id, commit, parser_version, generator_model,
         embedding_model, embedding_dimensions, BUSINESS_KNOWLEDGE_VERSION,
         BUSINESS_LINK_VERSION, BUSINESS_PROCESS_VERSION, BUSINESS_FACT_VERSION)


async def load_incremental_cache(
    connection, repository_id: int, parser_version: str,
    generator_model: str, embedding_model: str, embedding_dimensions: int,
) -> tuple[int | None, dict[str, KnowledgeDocument]]:
    snapshot_id = await connection.fetchval("""
        SELECT s.id FROM knowledge_snapshots s
        WHERE s.repository_id = $1 AND s.parser_version = $2
          AND s.generator_model = $3 AND s.embedding_model = $4
          AND s.embedding_dimensions = $5 AND s.status = 'published'
          AND (s.business_generation_status IS NULL OR s.business_generation_status = 'complete')
          AND s.document_count = (
              SELECT count(*) FROM knowledge_documents d
              WHERE d.snapshot_id = s.id AND d.source_hash IS NOT NULL
                AND d.embedding_hash IS NOT NULL AND d.embedding IS NOT NULL
          )
        LIMIT 1
    """, repository_id, parser_version, generator_model, embedding_model,
         embedding_dimensions)
    if snapshot_id is None:
        return None, {}
    rows = await connection.fetch("""
        SELECT kind, stable_key, title, content, evidence, fact_references,
               embedding::text AS embedding, source_hash, embedding_hash
        FROM knowledge_documents WHERE snapshot_id = $1
    """, snapshot_id)
    cache: dict[str, KnowledgeDocument] = {}
    for row in rows:
        evidence = row["evidence"]
        if isinstance(evidence, str):
            evidence = json.loads(evidence)
        references = row["fact_references"]
        if isinstance(references, str):
            references = json.loads(references)
        cache[row["stable_key"]] = KnowledgeDocument(
            kind=row["kind"], stable_key=row["stable_key"], title=row["title"],
            content=row["content"], evidence=evidence or [], references=references or [],
            embedding=_vector_values(row["embedding"]),
            source_hash=row["source_hash"], embedding_hash=row["embedding_hash"],
        )
    return snapshot_id, cache


async def finish_unchanged_task(
    connection, task_id: int, attempt: int, repository_id: int,
    branch: str, commit: str, snapshot_id: int, profile: dict,
    document_count: int, business_facts: list[BusinessFact] | None = None,
) -> None:
    stats = {
        "source_snapshot_id": snapshot_id,
        "total_documents": document_count,
        "reused_documents": document_count,
        "generated_summaries": 0,
        "generated_embeddings": 0,
        "embedding_requests": 0,
    }
    async with connection.transaction():
        if business_facts is not None:
            current_version = await connection.fetchval(
                "SELECT business_fact_version FROM knowledge_snapshots WHERE id = $1 FOR UPDATE",
                snapshot_id,
            )
            if current_version != BUSINESS_FACT_VERSION:
                await connection.execute(
                    "DELETE FROM business_facts WHERE snapshot_id = $1", snapshot_id
                )
                if business_facts:
                    await connection.executemany("""
                        INSERT INTO business_facts (
                            snapshot_id, stable_key, fact_type, source_type, module,
                            content, path, line_start, line_end, process_group
                        ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
                    """, [
                        (snapshot_id, fact.stable_key, fact.fact_type,
                         fact.source_type, fact.module, fact.content, fact.path,
                         fact.line_start, fact.line_end, fact.process_group)
                        for fact in business_facts
                    ])
                await connection.execute("""
                    UPDATE knowledge_snapshots SET business_fact_version = $2
                    WHERE id = $1
                """, snapshot_id, BUSINESS_FACT_VERSION)
        result = await connection.execute("""
            UPDATE scan_tasks SET status = 'succeeded', branch = $2, commit_id = $3,
                profile = $4::jsonb, scan_mode = 'unchanged', reuse_stats = $5::jsonb,
                reused_snapshot_id = $6, lease_until = NULL, error_summary = NULL,
                scan_progress = jsonb_build_object('phase', 'complete',
                    'completed', 10, 'total', 10, 'attempt', $7::int,
                    'phase_calls', 0, 'updated_at', now()),
                updated_at = now()
            WHERE id = $1 AND status = 'running' AND attempts = $7
        """, task_id, branch, commit, json.dumps(profile, ensure_ascii=False),
             json.dumps(stats), snapshot_id, attempt)
        if result != "UPDATE 1":
            raise RuntimeError("scan lease was lost before unchanged completion")
        await connection.execute("""
            UPDATE repositories SET default_branch = $2, last_commit = $3,
                updated_at = now() WHERE id = $1
        """, repository_id, branch, commit)
        # Resolver-only releases must be able to rebuild graph edges without
        # regenerating an otherwise unchanged knowledge snapshot.
        from stellawiki.cross_repository import refresh_cross_repository_calls
        graph_stats = await refresh_cross_repository_calls(connection, repository_id)
        await connection.execute("""
            UPDATE scan_tasks
            SET reuse_stats = reuse_stats || $2::jsonb WHERE id = $1
        """, task_id, json.dumps({"cross_repository": graph_stats}))


async def publish_and_finish_task(
    connection, task_id: int, attempt: int, repository_id: int,
    branch: str, commit: str, profile: dict, documents: list[KnowledgeDocument],
    checksum: str, parser_version: str, generator_model: str,
    embedding_model: str, embedding_dimensions: int,
    build_stats: dict | None = None, scan_mode: str = "full",
    business_facts: list[BusinessFact] | None = None,
    business_generation_status: str = "complete",
    business_links: list[BusinessTechnicalLink] | None = None,
    business_aliases: list[BusinessAlias] | None = None,
) -> int:
    if not re.fullmatch(r"[0-9a-f]{64}", checksum):
        raise ValueError("snapshot checksum must be SHA-256")
    if business_generation_status not in {"complete", "degraded"}:
        raise ValueError("invalid business generation status")
    if not documents or (business_generation_status == "complete" and
                         any(not document.embedding for document in documents)):
        raise ValueError("snapshot documents and embeddings are required")
    document_keys = {document.stable_key for document in documents}
    if len(document_keys) != len(documents):
        raise DuplicateDocumentKeyError("duplicate knowledge document stable keys before publication")
    fact_keys = {fact.stable_key for fact in business_facts or []}
    if any(link.business_key not in fact_keys | document_keys or
           link.technical_key not in document_keys or
           link.via_fact_key not in fact_keys for link in business_links or []):
        raise ValueError("business link target is missing from the snapshot")
    if any(alias.fact_key not in fact_keys for alias in business_aliases or []):
        raise ValueError("business alias source is missing from the snapshot")
    async with connection.transaction():
        snapshot_id = await connection.fetchval("""
            INSERT INTO knowledge_snapshots (
                task_id, repository_id, commit_id, parser_version, generator_model,
                embedding_model, embedding_dimensions, checksum, document_count,
                build_stats, business_fact_version, business_knowledge_version,
                business_generation_status, business_link_version,
                business_process_version, status
            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10::jsonb, $11, $12, $13, $14, $15, 'building')
            RETURNING id
        """, task_id, repository_id, commit, parser_version, generator_model,
             embedding_model, embedding_dimensions, checksum, len(documents),
             json.dumps(build_stats or {}), BUSINESS_FACT_VERSION,
             BUSINESS_KNOWLEDGE_VERSION, business_generation_status,
             BUSINESS_LINK_VERSION, BUSINESS_PROCESS_VERSION)
        await connection.executemany("""
            INSERT INTO knowledge_documents (
                snapshot_id, kind, stable_key, title, content, evidence, fact_references, embedding,
                source_hash, embedding_hash
            ) VALUES ($1, $2, $3, $4, $5, $6::jsonb, $7::jsonb, $8::vector, $9, $10)
        """, [
            (snapshot_id, document.kind, document.stable_key, document.title,
              document.content, json.dumps(document.evidence, ensure_ascii=False),
              json.dumps(document.references, ensure_ascii=False),
              _vector_literal(document.embedding) if document.embedding else None,
              document.source_hash,
             document.embedding_hash)
            for document in documents
        ])
        stored = await connection.fetchval(
            "SELECT count(*) FROM knowledge_documents WHERE snapshot_id = $1", snapshot_id
        )
        if stored != len(documents):
            raise RuntimeError("snapshot document count verification failed")
        if business_facts:
            await connection.executemany("""
                INSERT INTO business_facts (
                    snapshot_id, stable_key, fact_type, source_type, module,
                    content, path, line_start, line_end, process_group
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
            """, [
                (snapshot_id, fact.stable_key, fact.fact_type, fact.source_type,
                 fact.module, fact.content, fact.path, fact.line_start, fact.line_end,
                 fact.process_group)
                for fact in business_facts
            ])
            stored_facts = await connection.fetchval(
                "SELECT count(*) FROM business_facts WHERE snapshot_id = $1", snapshot_id
            )
            if stored_facts != len(business_facts):
                raise RuntimeError("business fact count verification failed")
        if business_links:
            await connection.executemany("""
                INSERT INTO business_technical_links (
                    snapshot_id, business_key, technical_key, relation_kind,
                    via_fact_key, business_evidence, technical_evidence
                ) VALUES ($1, $2, $3, $4, $5, $6::jsonb, $7::jsonb)
            """, [
                (snapshot_id, link.business_key, link.technical_key,
                 link.relation_kind, link.via_fact_key,
                 json.dumps(link.business_evidence, ensure_ascii=False),
                 json.dumps(link.technical_evidence, ensure_ascii=False))
                for link in business_links
            ])
            stored_links = await connection.fetchval(
                "SELECT count(*) FROM business_technical_links WHERE snapshot_id = $1", snapshot_id
            )
            if stored_links != len(business_links):
                raise RuntimeError("business link count verification failed")
        if business_aliases:
            await connection.executemany("""
                INSERT INTO business_aliases (
                    snapshot_id, term, alias, fact_key, path, line_start
                ) VALUES ($1, $2, $3, $4, $5, $6)
            """, [
                (snapshot_id, alias.term, alias.alias, alias.fact_key,
                 alias.path, alias.line_start)
                for alias in business_aliases
            ])
            stored_aliases = await connection.fetchval(
                "SELECT count(*) FROM business_aliases WHERE snapshot_id = $1", snapshot_id
            )
            if stored_aliases != len(business_aliases):
                raise RuntimeError("business alias count verification failed")
        task_result = await connection.execute("""
            UPDATE scan_tasks SET status = 'succeeded', branch = $2, commit_id = $3,
                profile = $4::jsonb, lease_until = NULL, error_summary = NULL,
                scan_mode = $5, reuse_stats = $6::jsonb, reused_snapshot_id = NULL,
                scan_progress = jsonb_build_object('phase', 'complete',
                    'completed', 10, 'total', 10, 'attempt', $7::int,
                    'phase_calls', 0, 'updated_at', now()),
                updated_at = now()
            WHERE id = $1 AND status = 'running' AND attempts = $7
        """, task_id, branch, commit, json.dumps(profile, ensure_ascii=False),
             scan_mode, json.dumps(build_stats or {}), attempt)
        if task_result != "UPDATE 1":
            raise RuntimeError("scan lease was lost before snapshot publication")
        await connection.execute("""
            UPDATE knowledge_snapshots SET status = 'archived'
            WHERE repository_id = $1 AND status = 'published'
        """, repository_id)
        await connection.execute("""
            UPDATE knowledge_snapshots SET status = 'published', published_at = now()
            WHERE id = $1
        """, snapshot_id)
        await connection.execute("""
            UPDATE repositories SET default_branch = $2, last_commit = $3,
                updated_at = now() WHERE id = $1
        """, repository_id, branch, commit)
        from stellawiki.cross_repository import refresh_cross_repository_calls
        graph_stats = await refresh_cross_repository_calls(connection, repository_id)
        await connection.execute("""
            UPDATE knowledge_snapshots
            SET build_stats = build_stats || $2::jsonb WHERE id = $1
        """, snapshot_id, json.dumps({"cross_repository": graph_stats}))
        await connection.execute("""
            UPDATE scan_tasks
            SET reuse_stats = reuse_stats || $2::jsonb WHERE id = $1
        """, task_id, json.dumps({"cross_repository": graph_stats}))
    return snapshot_id


_BUSINESS_DOCUMENT_FILTER = """
    AND ($4::text IS NULL OR d.kind = $4)
    AND ($5::text IS NULL OR EXISTS (
        SELECT 1 FROM business_facts f
        WHERE f.snapshot_id = d.snapshot_id AND f.fact_type = $5
          AND (EXISTS (
              SELECT 1 FROM jsonb_array_elements(d.fact_references) ref
              WHERE ref->>'stable_key' = f.stable_key
          ) OR EXISTS (
              SELECT 1 FROM business_technical_links l
              WHERE l.snapshot_id = d.snapshot_id AND l.business_key = f.stable_key
                AND l.technical_key = d.stable_key
          ))
    ))
    AND ($6::text IS NULL OR d.stable_key = 'module:' || $6
      OR EXISTS (
        SELECT 1 FROM jsonb_array_elements(d.evidence) source
        WHERE source->>'path' = $6 OR left(source->>'path', length($6) + 1) = $6 || '/'
      ) OR EXISTS (
        SELECT 1 FROM business_facts f
        WHERE f.snapshot_id = d.snapshot_id AND f.module = $6
          AND (EXISTS (
              SELECT 1 FROM jsonb_array_elements(d.fact_references) ref
              WHERE ref->>'stable_key' = f.stable_key
          ) OR EXISTS (
              SELECT 1 FROM business_technical_links l
              WHERE l.snapshot_id = d.snapshot_id AND l.business_key = f.stable_key
                AND l.technical_key = d.stable_key
          ))
      ))
"""

_ALIAS_DOCUMENT_MATCH = """
    EXISTS (
      SELECT 1 FROM business_aliases a
      WHERE a.snapshot_id = d.snapshot_id
        AND (a.term ILIKE '%' || $1 || '%' OR a.alias ILIKE '%' || $1 || '%')
        AND (EXISTS (
          SELECT 1 FROM jsonb_array_elements(d.fact_references) ref
          WHERE ref->>'stable_key' = a.fact_key
        ) OR EXISTS (
          SELECT 1 FROM business_technical_links l
          WHERE l.snapshot_id = d.snapshot_id AND l.business_key = a.fact_key
            AND l.technical_key = d.stable_key
        ))
    )
"""

_ALIAS_FACT_MATCH = """
    EXISTS (
      SELECT 1 FROM business_aliases a
      WHERE a.snapshot_id = f.snapshot_id AND a.fact_key = f.stable_key
        AND (a.term ILIKE '%' || $1 || '%' OR a.alias ILIKE '%' || $1 || '%')
    )
"""


async def keyword_search(connection, query: str, repository_id: int | None,
                         limit: int, knowledge_kind: str | None = None,
                         business_type: str | None = None,
                         module: str | None = None) -> list[dict]:
    rows: list[dict] = []
    if knowledge_kind != "business-fact":
        document_rows = await connection.fetch(f"""
        SELECT d.id, d.id AS source_id, d.stable_key, d.kind, d.title, d.content,
               d.evidence, NULL::text AS business_type, NULL::text AS module,
               s.id AS snapshot_id, s.commit_id, s.checksum,
               r.id AS repository_id, r.name AS repository_name,
               similarity(d.title || ' ' || d.content, $1)
                 + CASE WHEN {_ALIAS_DOCUMENT_MATCH} THEN 1.0 ELSE 0.0 END AS score
        FROM knowledge_documents d
        JOIN knowledge_snapshots s ON s.id = d.snapshot_id AND s.status = 'published'
        JOIN repositories r ON r.id = s.repository_id
        WHERE ($2::bigint IS NULL OR r.id = $2)
          AND d.kind <> 'wiki-plan'
          {_BUSINESS_DOCUMENT_FILTER}
          AND (d.title ILIKE '%' || $1 || '%' OR d.content ILIKE '%' || $1 || '%'
            OR {_ALIAS_DOCUMENT_MATCH})
        ORDER BY score DESC, d.id
        LIMIT $3
    """, query, repository_id, limit, knowledge_kind, business_type, module)
        rows.extend(dict(row) for row in document_rows)
    if knowledge_kind is None or knowledge_kind == "business-fact":
        fact_rows = await connection.fetch(f"""
            SELECT -f.id AS id, f.id AS source_id, f.stable_key,
                   'business-fact'::text AS kind,
                   f.fact_type || ' · ' || f.path || ':' || f.line_start AS title,
                   f.content,
                   jsonb_build_array(jsonb_build_object(
                     'path', f.path, 'line_start', f.line_start,
                     'line_end', f.line_end)) AS evidence,
                   f.fact_type AS business_type, f.module,
                   s.id AS snapshot_id, s.commit_id, s.checksum,
                   r.id AS repository_id, r.name AS repository_name,
                   similarity(f.content, $1)
                     + CASE WHEN {_ALIAS_FACT_MATCH} THEN 1.0 ELSE 0.0 END AS score
            FROM business_facts f
            JOIN knowledge_snapshots s ON s.id = f.snapshot_id AND s.status = 'published'
            JOIN repositories r ON r.id = s.repository_id
            WHERE ($2::bigint IS NULL OR r.id = $2)
              AND ($4::text IS NULL OR f.fact_type = $4)
              AND ($5::text IS NULL OR f.module = $5)
              AND (f.content ILIKE '%' || $1 || '%' OR {_ALIAS_FACT_MATCH})
            ORDER BY score DESC, f.id LIMIT $3
        """, query, repository_id, limit, business_type, module)
        rows.extend(dict(row) for row in fact_rows)
    output = sorted(rows, key=lambda row: (-float(row["score"]), row["id"]))[:limit]
    for row in output:
        if isinstance(row["evidence"], str):
            row["evidence"] = json.loads(row["evidence"])
    return output


async def has_missing_embeddings(connection, repository_id: int | None) -> bool:
    return bool(await connection.fetchval("""
        SELECT EXISTS (
            SELECT 1 FROM knowledge_documents d
            JOIN knowledge_snapshots s ON s.id = d.snapshot_id
            WHERE s.status = 'published'
              AND ($1::bigint IS NULL OR s.repository_id = $1)
              AND d.embedding IS NULL
        )
    """, repository_id))


async def semantic_search(connection, vector: list[float], repository_id: int | None,
                          limit: int, knowledge_kind: str | None = None,
                          business_type: str | None = None,
                          module: str | None = None) -> list[dict]:
    rows = await connection.fetch(f"""
        SELECT d.id, d.id AS source_id, d.stable_key, d.kind, d.title, d.content,
               d.evidence, NULL::text AS business_type, NULL::text AS module,
               s.id AS snapshot_id, s.commit_id, s.checksum,
               r.id AS repository_id, r.name AS repository_name,
               1 - (d.embedding <=> $1::vector) AS score
        FROM knowledge_documents d
        JOIN knowledge_snapshots s ON s.id = d.snapshot_id AND s.status = 'published'
        JOIN repositories r ON r.id = s.repository_id
        WHERE ($2::bigint IS NULL OR r.id = $2)
          AND d.kind <> 'wiki-plan'
          AND d.embedding IS NOT NULL
          {_BUSINESS_DOCUMENT_FILTER}
        ORDER BY d.embedding <=> $1::vector, d.id
        LIMIT $3
    """, _vector_literal(vector), repository_id, limit,
         knowledge_kind, business_type, module)
    output = [dict(row) for row in rows]
    for row in output:
        if isinstance(row["evidence"], str):
            row["evidence"] = json.loads(row["evidence"])
    return output


async def import_repositories(connection, specs: list[RepositorySpec]) -> list[int]:
    task_ids: list[int] = []
    for spec in specs:
        async with connection.transaction():
            repository_id = await connection.fetchval("""
                INSERT INTO repositories (name, ssh_url) VALUES ($1, $2)
                ON CONFLICT (ssh_url) DO UPDATE SET
                    name = EXCLUDED.name, updated_at = now()
                RETURNING id
            """, spec.name, spec.ssh_url)
            active = await connection.fetchval("""
                SELECT id FROM scan_tasks
                WHERE repository_id = $1 AND status IN ('queued', 'running')
                ORDER BY id DESC LIMIT 1
            """, repository_id)
            task_id = active or await connection.fetchval("""
                INSERT INTO scan_tasks (repository_id) VALUES ($1) RETURNING id
            """, repository_id)
            task_ids.append(task_id)
    return task_ids


async def claim_task(connection, task_id: int):
    lease_seconds = int(os.getenv("SCAN_LEASE_SECONDS", "300"))
    return await connection.fetchrow("""
        UPDATE scan_tasks SET status = 'running', attempts = attempts + 1,
            lease_until = now() + ($2::double precision * interval '1 second'),
            heartbeat_at = now(), started_at = COALESCE(started_at, now()),
            error_summary = NULL,
            scan_progress = jsonb_build_object('phase', 'clone', 'completed', 0,
                'total', 10, 'attempt', attempts + 1, 'phase_calls', 0,
                'updated_at', now()), updated_at = now()
        WHERE id = $1 AND status = 'queued' AND attempts < max_attempts
        RETURNING id, repository_id, attempts
    """, task_id, lease_seconds)


async def update_scan_progress(connection, task_id: int, attempt: int,
                               phase: str, completed: int,
                               phase_calls: int = 0) -> None:
    result = await connection.execute("""
        UPDATE scan_tasks SET scan_progress = jsonb_build_object(
            'phase', $3::text,
            'completed', GREATEST(COALESCE((scan_progress->>'completed')::int, 0), $4::int),
            'total', 10, 'attempt', $2::int, 'phase_calls', $5::int,
            'updated_at', now())
        WHERE id = $1 AND status = 'running' AND attempts = $2
    """, task_id, attempt, phase, completed, phase_calls)
    if result != "UPDATE 1":
        raise RuntimeError("scan progress lease is no longer owned by this attempt")


async def heartbeat(connection, task_id: int, attempt: int) -> None:
    lease_seconds = int(os.getenv("SCAN_LEASE_SECONDS", "300"))
    result = await connection.execute("""
        UPDATE scan_tasks SET heartbeat_at = now(),
            lease_until = now() + ($3::double precision * interval '1 second'),
            updated_at = now()
        WHERE id = $1 AND status = 'running' AND attempts = $2
    """, task_id, attempt, lease_seconds)
    if result != "UPDATE 1":
        raise RuntimeError("scan lease is no longer owned by this attempt")


async def finish_task(connection, task_id: int, attempt: int, repository_id: int,
                      branch: str, commit: str, profile: dict) -> None:
    import json

    async with connection.transaction():
        result = await connection.execute("""
            UPDATE scan_tasks SET status = 'succeeded', branch = $2, commit_id = $3,
                profile = $4::jsonb, lease_until = NULL, error_summary = NULL,
                updated_at = now()
            WHERE id = $1 AND status = 'running' AND attempts = $5
        """, task_id, branch, commit, json.dumps(profile), attempt)
        if result != "UPDATE 1":
            raise RuntimeError("scan lease was lost before completion")
        await connection.execute("""
            UPDATE repositories SET default_branch = $2, last_commit = $3,
                updated_at = now() WHERE id = $1
        """, repository_id, branch, commit)


async def fail_task(connection, task_id: int, attempt: int, summary: str,
                    retryable: bool = True) -> None:
    await connection.execute("""
        UPDATE scan_tasks SET
            status = CASE WHEN $4 AND attempts < max_attempts
                THEN 'queued' ELSE 'failed' END,
            error_summary = $2, lease_until = NULL, last_enqueued_at = NULL,
            updated_at = now()
        WHERE id = $1 AND status = 'running' AND attempts = $3
    """, task_id, summary[:300], attempt, retryable)


async def requeue_expired(connection) -> None:
    await connection.execute("""
        UPDATE scan_tasks SET
            status = CASE WHEN attempts < max_attempts THEN 'queued' ELSE 'failed' END,
            error_summary = 'worker lease expired', lease_until = NULL,
            last_enqueued_at = NULL, updated_at = now()
        WHERE status = 'running' AND lease_until < now()
    """)
