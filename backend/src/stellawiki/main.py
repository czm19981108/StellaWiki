from contextlib import asynccontextmanager
import os
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Query, Response, status
from pydantic import BaseModel, Field

from stellawiki import __version__
from stellawiki.analyzers import RepositoryProfiler
from stellawiki.cross_repository import (
    cross_repository_call_counts, list_cross_repository_calls,
)
from stellawiki.model_client import ModelClient
from stellawiki.operations import check_postgres, check_rabbitmq
from stellawiki.pagination import effective_page_number, page_metadata
from stellawiki.portal_store import (
    ensure_portal_schema, list_repositories, list_tasks, model_call_report,
    model_call_count, record_model_call, repository_count, repository_detail,
    task_counts,
)
from stellawiki.repository_tasks import repository_spec_from_ssh
from stellawiki.scan_store import (
    connect_postgres, ensure_knowledge_schema, ensure_schema, has_missing_embeddings,
    keyword_search,
    import_repositories, semantic_search,
)
from stellawiki.search_service import hybrid_results


@asynccontextmanager
async def lifespan(_app: FastAPI):
    database = await connect_postgres()
    try:
        await ensure_schema(database)
        await ensure_knowledge_schema(
            database, int(os.getenv("EMBEDDING_DIMENSIONS", "1024"))
        )
        await ensure_portal_schema(database)
    finally:
        await database.close()
    yield


app = FastAPI(title="StellaWiki API", version=__version__, lifespan=lifespan)
profiler = RepositoryProfiler()


class ScanRequest(BaseModel):
    ssh_url: str = Field(min_length=1, max_length=1000)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "stellawiki-api", "version": __version__}


@app.get("/ready")
async def readiness(response: Response) -> dict[str, object]:
    checks: dict[str, str] = {}
    for name, check in (("postgres", check_postgres), ("rabbitmq", check_rabbitmq)):
        try:
            await check()
            checks[name] = "ok"
        except Exception as exc:  # readiness must report all dependency failures
            checks[name] = f"failed: {type(exc).__name__}"
    ready = all(value == "ok" for value in checks.values())
    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": "ready" if ready else "not-ready", "checks": checks}


@app.get("/api/v1/admin/profile")
def profile_repository(path: str = Query(..., min_length=1)) -> dict:
    """Temporary trial endpoint; production will profile managed workspaces only."""
    try:
        return profiler.profile(Path(path)).to_dict()
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/v1/repositories")
async def repositories(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    q: str | None = Query(default=None, min_length=1, max_length=120),
    sort: Literal["name", "recent"] = "recent",
) -> dict:
    database = await connect_postgres()
    try:
        normalized_query = q.strip() if q else None
        total = await repository_count(database, normalized_query)
        effective_page = effective_page_number(page, page_size, total)
        rows = await list_repositories(
            database, page_size, (effective_page - 1) * page_size,
            normalized_query, sort,
        )
        return {
            "count": len(rows), "repositories": rows,
            **page_metadata(effective_page, page_size, total),
        }
    finally:
        await database.close()


@app.post("/api/v1/scans", status_code=status.HTTP_202_ACCEPTED)
async def submit_scan(request: ScanRequest) -> dict:
    try:
        spec = repository_spec_from_ssh(request.ssh_url)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    database = await connect_postgres()
    try:
        task_id = (await import_repositories(database, [spec]))[0]
        task = await database.fetchrow(
            "SELECT repository_id, status FROM scan_tasks WHERE id = $1", task_id
        )
        return {
            "task_id": task_id,
            "repository_id": task["repository_id"],
            "repository_name": spec.name,
            "ssh_url": spec.ssh_url,
            "status": task["status"],
        }
    finally:
        await database.close()


@app.get("/api/v1/repositories/{repository_id}")
async def repository(
    repository_id: int,
    kind: str | None = Query(default=None, min_length=1, max_length=80),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=12, ge=1, le=100),
    document_id: int | None = Query(default=None, ge=1),
    stable_key: str | None = Query(default=None, min_length=1, max_length=200),
) -> dict:
    database = await connect_postgres()
    try:
        result = await repository_detail(
            database, repository_id, kind, page_size, (page - 1) * page_size,
            document_id, stable_key,
        )
        if result is None:
            raise HTTPException(status_code=404, detail="repository not found")
        result.update(page_metadata(
            result.pop("documents_page"), page_size,
            result.pop("documents_total"),
        ))
        return result
    finally:
        await database.close()


@app.get("/api/v1/tasks")
async def tasks(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    limit: int | None = Query(default=None, ge=1, le=500),
) -> dict:
    database = await connect_postgres()
    try:
        effective_size = limit or page_size
        counts = await task_counts(database)
        effective_page = effective_page_number(page, effective_size, counts["total"])
        rows = await list_tasks(
            database, effective_size, (effective_page - 1) * effective_size
        )
        return {
            "count": len(rows), "tasks": rows, "status_counts": counts,
            **page_metadata(effective_page, effective_size, counts["total"]),
        }
    finally:
        await database.close()


@app.get("/api/v1/model-calls")
async def model_calls(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    limit: int | None = Query(default=None, ge=1, le=500),
) -> dict:
    database = await connect_postgres()
    try:
        effective_size = limit or page_size
        total = await model_call_count(database)
        effective_page = effective_page_number(page, effective_size, total)
        report = await model_call_report(
            database, effective_size, (effective_page - 1) * effective_size
        )
        return {
            **report,
            **page_metadata(effective_page, effective_size, total),
        }
    finally:
        await database.close()


@app.get("/api/v1/call-chains")
async def call_chains(
    repository_id: int | None = Query(default=None, ge=1),
    match_status: Literal["confirmed", "candidate", "ambiguous", "unresolved"] | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    limit: int | None = Query(default=None, ge=1, le=1000),
) -> dict:
    database = await connect_postgres()
    try:
        effective_size = limit or page_size
        counts = await cross_repository_call_counts(
            database, repository_id, match_status
        )
        effective_page = effective_page_number(page, effective_size, counts["total"])
        rows = await list_cross_repository_calls(
            database, repository_id, match_status, effective_size,
            (effective_page - 1) * effective_size,
        )
        return {
            "count": len(rows), "calls": rows, "status_counts": counts,
            **page_metadata(effective_page, effective_size, counts["total"]),
        }
    finally:
        await database.close()


@app.get("/api/v1/search")
async def search_knowledge(
    q: str = Query(..., min_length=1, max_length=200),
    mode: Literal["keyword", "semantic", "hybrid"] = "hybrid",
    repository_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=10, ge=1, le=50),
    knowledge_kind: str | None = Query(default=None, max_length=80),
    business_type: str | None = Query(default=None, max_length=50),
    module: str | None = Query(default=None, max_length=120),
) -> dict:
    """Search only atomically published knowledge snapshots."""
    database = await connect_postgres()
    try:
        expanded_limit = min(limit * 3, 100)
        keyword_rows = (
            await keyword_search(database, q, repository_id, expanded_limit,
                                 knowledge_kind, business_type, module)
            if mode in ("keyword", "hybrid") else []
        )
        semantic_rows: list[dict] = []
        semantic_status = "available"
        if mode in ("semantic", "hybrid") and knowledge_kind == "business-fact":
            if mode == "semantic":
                raise HTTPException(status_code=503, detail="business facts have no semantic index")
            semantic_status = "unavailable"
        elif mode in ("semantic", "hybrid"):
            missing_embeddings = await has_missing_embeddings(database, repository_id)
            if missing_embeddings and mode == "semantic":
                raise HTTPException(status_code=503, detail="semantic index is unavailable")
            if missing_embeddings:
                semantic_status = "unavailable"
            else:
                trace_id = f"search-{uuid4()}"

                async def record(event: dict) -> None:
                    await record_model_call(
                        database, task_id=None, repository_id=repository_id,
                        trace_id=trace_id, event=event,
                    )

                try:
                    client = ModelClient.from_env()
                    client.recorder = record
                    query_vector = (await client.embed([q], phase="search-embedding"))[0]
                except RuntimeError as exc:
                    if mode == "semantic":
                        raise HTTPException(
                            status_code=503, detail="embedding service is unavailable"
                        ) from exc
                    semantic_status = "unavailable"
                else:
                    semantic_rows = await semantic_search(
                        database, query_vector, repository_id, expanded_limit,
                        knowledge_kind, business_type, module,
                    )
        if mode == "hybrid":
            results = hybrid_results(keyword_rows, semantic_rows, limit)
        else:
            results = (keyword_rows or semantic_rows)[:limit]
            for item in results:
                item["score"] = float(item["score"])
        return {"query": q, "mode": mode, "semantic_status": semantic_status,
                "filters": {"knowledge_kind": knowledge_kind,
                            "business_type": business_type, "module": module},
                "count": len(results), "results": results}
    finally:
        await database.close()
