"""Durable repository scan, knowledge generation and atomic publication worker."""

import asyncio
import hashlib
import json
import logging
import os
import shutil
from dataclasses import asdict
from pathlib import Path

import aio_pika
import asyncpg

from stellawiki.analyzers import RepositoryProfiler
from stellawiki.business_facts import BUSINESS_FACT_VERSION, extract_business_facts
from stellawiki.business_knowledge import build_business_documents
from stellawiki.business_wiki import build_business_wiki
from stellawiki.business_links import (
    BUSINESS_LINK_VERSION, build_business_technical_links, extract_explicit_aliases,
)
from stellawiki.business_process import (
    BUSINESS_PROCESS_VERSION, build_business_process_documents,
)
from stellawiki.errors import failure_summary
from stellawiki.knowledge import KnowledgeBuilder, snapshot_checksum
from stellawiki.model_client import ModelClient, SummaryTruncatedError
from stellawiki.operations import connect_rabbitmq
from stellawiki.portal_store import ensure_portal_schema, record_model_call
from stellawiki.repository_tasks import checkout_default_branch
from stellawiki.scan_store import (
    DuplicateDocumentKeyError, claim_task, ensure_knowledge_schema, ensure_schema, fail_task, heartbeat,
    find_unchanged_snapshot, finish_unchanged_task, load_incremental_cache,
    postgres_kwargs, publish_and_finish_task, requeue_expired, update_scan_progress,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("stellawiki.worker")
QUEUE_NAME = "stellawiki.scan"
PARSER_VERSION = "m9-wiki-v5"
MODEL_PROGRESS = {"module-summary": 3, "repository-summary": 4,
                  "wiki-plan": 5, "wiki-page": 6,
                  "business-overview": 7, "business-terms": 7,
                  "business-rules": 7, "business-dictionary": 7,
                  "document-embedding": 8}


def _source_backed_fallback_documents(builder: KnowledgeBuilder, profile: dict):
    """Use the same key deduplication as normal generation before publication."""
    documents = builder._deduplicate(builder._fact_documents(profile))
    for summary in getattr(builder, "completed_modules", []):
        summary.embedding_hash = builder._fingerprint(f"{summary.title}\n{summary.content}")
    for document in documents:
        document.source_hash = hashlib.sha256(
            f"{document.kind}\n{document.stable_key}\n{document.content}".encode()
        ).hexdigest()
        document.embedding_hash = hashlib.sha256(
            f"{document.title}\n{document.content}".encode()
        ).hexdigest()
    return documents + list(getattr(builder, "completed_modules", []))


async def dispatch(pool, channel) -> None:
    while True:
        try:
            async with pool.acquire() as database:
                await requeue_expired(database)
                task_ids = await database.fetch("""
                    SELECT id FROM scan_tasks
                    WHERE status = 'queued' AND last_enqueued_at IS NULL
                    ORDER BY id LIMIT 100
                """)
            for row in task_ids:
                task_id = row["id"]
                await channel.default_exchange.publish(
                    aio_pika.Message(
                        body=str(task_id).encode("ascii"),
                        delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                    ),
                    routing_key=QUEUE_NAME,
                )
                async with pool.acquire() as database:
                    await database.execute("""
                        UPDATE scan_tasks SET last_enqueued_at = now()
                        WHERE id = $1 AND status = 'queued'
                    """, task_id)
        except Exception:
            logger.exception("task dispatch failed; retrying")
        await asyncio.sleep(10)


async def keep_lease(pool, task_id: int, attempt: int) -> None:
    heartbeat_seconds = float(os.getenv("SCAN_HEARTBEAT_SECONDS", "30"))
    retry_seconds = float(os.getenv("SCAN_HEARTBEAT_RETRY_SECONDS", "5"))
    delay = heartbeat_seconds
    while True:
        await asyncio.sleep(delay)
        try:
            async with pool.acquire() as database:
                await heartbeat(database, task_id, attempt)
        except Exception:
            delay = retry_seconds
            logger.exception(
                "scan task %s attempt %s heartbeat failed; retrying in %ss",
                task_id, attempt, retry_seconds,
            )
        else:
            delay = heartbeat_seconds


async def stop_lease(lease: asyncio.Task, task_id: int, attempt: int) -> None:
    lease.cancel()
    try:
        await lease
    except asyncio.CancelledError:
        pass
    except Exception:
        logger.exception(
            "scan task %s attempt %s lease task stopped unexpectedly",
            task_id, attempt,
        )


async def process_task(pool, task_id: int, workspace_root: Path) -> None:
    async with pool.acquire() as database:
        task = await claim_task(database, task_id)
        if task is None:  # duplicate or already finished message
            return
        repository = await database.fetchrow(
            "SELECT name, ssh_url FROM repositories WHERE id = $1", task["repository_id"]
        )
    attempt = task["attempts"]
    logger.info("scan task %s attempt %s started", task_id, attempt)
    lease = asyncio.create_task(keep_lease(pool, task_id, attempt))
    checkout = None
    try:
        checkout, branch, commit = await asyncio.to_thread(
            checkout_default_branch, repository["ssh_url"], workspace_root
        )
        async def progress(phase: str, completed: int, phase_calls: int = 0) -> None:
            async with pool.acquire() as database:
                await update_scan_progress(database, task_id, attempt, phase,
                                           completed, phase_calls)

        await progress("profile", 1)
        phase_calls: dict[str, int] = {}
        async def record(event: dict) -> None:
            phase = event["phase"]
            phase_calls[phase] = phase_calls.get(phase, 0) + 1
            async with pool.acquire() as database:
                await record_model_call(
                    database, task_id=task_id, repository_id=task["repository_id"],
                    trace_id=f"scan-{task_id}-attempt-{attempt}", event=event,
                )
                if phase in MODEL_PROGRESS:
                    await update_scan_progress(database, task_id, attempt, phase,
                                               MODEL_PROGRESS[phase], phase_calls[phase])

        client = ModelClient.from_env()
        client.recorder = record
        metadata = {
            "parser_version": PARSER_VERSION,
            "generator_model": client.chat_model,
            "embedding_model": client.embedding_model,
            "embedding_dimensions": client.dimensions,
        }
        async with pool.acquire() as database:
            unchanged = await find_unchanged_snapshot(
                database, task["repository_id"], commit, **metadata,
            )
        if unchanged is not None:
            profile_data = unchanged["profile"] or {}
            if isinstance(profile_data, str):
                profile_data = json.loads(profile_data)
            business_facts = None
            if unchanged["business_fact_version"] != BUSINESS_FACT_VERSION:
                business_facts = await asyncio.to_thread(
                    extract_business_facts, checkout, profile_data.get("modules") or []
                )
            async with pool.acquire() as database:
                await finish_unchanged_task(
                    database, task_id, attempt, task["repository_id"], branch,
                    commit, unchanged["snapshot_id"], profile_data,
                    unchanged["document_count"], business_facts=business_facts,
                )
            logger.info(
                "scan task %s reused unchanged snapshot %s at %s (%s documents)",
                task_id, unchanged["snapshot_id"], commit,
                unchanged["document_count"],
            )
            return

        profile = await asyncio.to_thread(RepositoryProfiler().profile, checkout)
        profile_data = profile.to_dict()
        await progress("business-facts", 2)
        extraction_stats: dict = {}
        business_facts = await asyncio.to_thread(
            extract_business_facts, checkout, profile.modules, extraction_stats
        )
        await progress("module-summary", 3)
        async with pool.acquire() as database:
            source_snapshot_id, cache = await load_incremental_cache(
                database, task["repository_id"], **metadata,
            )
        builder = KnowledgeBuilder(client, cache=cache)
        degraded_reasons: list[str] = []
        try:
            documents = await builder.build(
                repository["name"], branch, commit, profile_data, embed=False,
                build_wiki=False,
            )
        except (RuntimeError, SummaryTruncatedError) as exc:
            logger.warning("scan task %s technical generation degraded: %s", task_id, type(exc).__name__)
            degraded_reasons.append("chat")
            documents = _source_backed_fallback_documents(builder, profile_data)
        if builder.stats.get("wiki_plan_fallback_reason"):
            degraded_reasons.append("wiki-plan")
            logger.warning(
                "scan task %s wiki plan used source-backed fallback: %s",
                task_id, builder.stats["wiki_plan_fallback_reason"],
            )
        if builder.stats.get("wiki_page_fallbacks"):
            degraded_reasons.append("wiki-page")
            logger.warning(
                "scan task %s wiki pages used source-backed fallback: %s",
                task_id, builder.stats["wiki_page_fallbacks"],
            )
        business_stats: dict = {}
        await progress("business-pages", 7)
        business_documents, business_degraded = await build_business_documents(
            business_facts, client, use_model="chat" not in degraded_reasons,
            cache=cache, stats=business_stats,
        )
        documents.extend(business_documents)
        process_documents = build_business_process_documents(business_facts)
        documents.extend(process_documents)
        wiki_stats: dict = {}
        wiki_documents = await build_business_wiki(
            repository["name"], business_facts, documents, client, stats=wiki_stats,
            use_model=True, cache=cache,
        )
        documents.extend(wiki_documents)
        wiki_stats["generated_wiki_pages"] = sum(
            item.kind == "wiki-page" for item in wiki_documents
        )
        wiki_stats["wiki_page_fallbacks"] = wiki_stats.get("business_wiki_page_failures", [])
        wiki_stats["wiki_plan_fallback_reason"] = (
            None if wiki_stats.get("business_wiki_plan_status") == "complete"
            else wiki_stats.get("business_wiki_plan_status", "NoSourceRecords")
        )
        if wiki_stats.get("business_wiki_plan_status") != "complete":
            degraded_reasons.append("wiki-plan")
        if wiki_stats.get("business_wiki_page_failures"):
            degraded_reasons.append("wiki-page")
        business_links = build_business_technical_links(business_facts, documents)
        business_aliases = extract_explicit_aliases(business_facts)
        if business_degraded:
            degraded_reasons.append("business-chat")
            if business_stats["business_page_failures"]:
                logger.warning("scan task %s business pages used source-backed fallback: %s",
                               task_id, business_stats["business_page_failures"])
            if business_stats["business_validation_failures"]:
                logger.warning("scan task %s business format validation failed: %s",
                               task_id, business_stats["business_validation_failures"])
        if not documents:
            raise RuntimeError("no source-backed documents were produced")
        await progress("embedding", 8)
        try:
            await builder._embed(documents)
        except RuntimeError as exc:
            logger.warning("scan task %s embedding degraded: %s", task_id, type(exc).__name__)
            degraded_reasons.append("embedding")
            # Keep completed batches for the next incremental retry.
        build_stats = dict(builder.stats)
        build_stats["retry_schema"] = 1
        build_stats.update(business_stats)
        build_stats.update(wiki_stats)
        build_stats["business_extraction"] = extraction_stats
        build_stats["total_documents"] = len(documents)
        build_stats["business_facts"] = len(business_facts)
        build_stats["business_links"] = len(business_links)
        build_stats["business_aliases"] = len(business_aliases)
        build_stats["business_process_pages"] = len(process_documents)
        build_stats["business_generation_status"] = (
            "degraded" if business_degraded or any(
                reason in degraded_reasons for reason in ("embedding", "wiki-plan", "wiki-page")
            ) else "complete"
        )
        build_stats["degraded_reasons"] = degraded_reasons
        build_stats["source_snapshot_id"] = source_snapshot_id
        scan_mode = "incremental" if (
            build_stats["reused_summaries"] or build_stats["reused_embeddings"]
        ) else "full"
        checksum = snapshot_checksum(task["repository_id"], commit, documents, {
            **metadata, "business_link_version": BUSINESS_LINK_VERSION,
            "business_process_version": BUSINESS_PROCESS_VERSION,
            "business_links": [asdict(link) for link in business_links],
            "business_aliases": [asdict(alias) for alias in business_aliases],
        })
        await progress("publish", 9)
        async with pool.acquire() as database:
            snapshot_id = await publish_and_finish_task(
                database, task_id, attempt, task["repository_id"], branch, commit,
                profile_data, documents, checksum, build_stats=build_stats,
                scan_mode=scan_mode, business_facts=business_facts,
                business_links=business_links, business_aliases=business_aliases,
                business_generation_status=build_stats["business_generation_status"],
                **metadata,
            )
        logger.info(
            "scan task %s published %s snapshot %s at %s (%s documents; "
            "%s summaries and %s embeddings reused)",
            task_id, scan_mode, snapshot_id, commit, len(documents),
            build_stats["reused_summaries"], build_stats["reused_embeddings"],
        )
    except Exception as exc:
        summary = failure_summary(exc)
        try:
            async with pool.acquire() as database:
                await fail_task(
                    database, task_id, attempt, summary,
                    retryable=not isinstance(exc, (SummaryTruncatedError, DuplicateDocumentKeyError)),
                )
        except Exception:
            logger.exception(
                "scan task %s attempt %s failure state could not be stored; "
                "the lease reaper will recover it",
                task_id, attempt,
            )
        logger.exception("scan task %s failed: %s", task_id, summary)
    finally:
        await stop_lease(lease, task_id, attempt)
        if checkout is not None:
            await asyncio.to_thread(shutil.rmtree, checkout)


async def consume(pool, queue, workspace_root: Path) -> None:
    async with queue.iterator() as messages:
        async for message in messages:
            async with message.process(requeue=True):
                try:
                    task_id = int(message.body.decode("ascii"))
                except ValueError:
                    logger.warning("discarding invalid scan message")
                    continue
                await process_task(pool, task_id, workspace_root)


async def run() -> None:
    workspace_root = Path(os.getenv("STELLA_WORKSPACE_ROOT", "/workspaces")).resolve()
    workspace_root.mkdir(parents=True, exist_ok=True)
    pool = await asyncpg.create_pool(**postgres_kwargs(), min_size=1, max_size=4)
    try:
        connection = await connect_rabbitmq()
        try:
            async with pool.acquire() as database:
                await ensure_schema(database)
                await ensure_knowledge_schema(
                    database, int(os.getenv("EMBEDDING_DIMENSIONS", "1024"))
                )
                await ensure_portal_schema(database)
            channel = await connection.channel(publisher_confirms=True)
            await channel.set_qos(prefetch_count=1)
            queue = await channel.declare_queue(QUEUE_NAME, durable=True)
            logger.info("worker ready; queued scans will be dispatched")
            await asyncio.gather(dispatch(pool, channel), consume(pool, queue, workspace_root))
        finally:
            await connection.close()
    finally:
        await pool.close()


if __name__ == "__main__":
    asyncio.run(run())
