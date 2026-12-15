"""Optional local comparison, never included in application images."""
import json
from pathlib import Path

from fastapi.responses import JSONResponse
from stellawiki.main import app


def load_sample(repo_id, name):
    source = Path("/cache") / f"deepwiki_cache_local_local_{name}_zh.json"
    data = json.loads(source.read_text(encoding="utf8"))
    docs, sections = [], []
    for group in data["wiki_structure"]["sections"]:
        pages = []
        for key in group["pages"]:
            page = data["generated_pages"][key]
            pages.append(dict(id=key, title=page["title"], objective="DeepWiki-Open 缓存原文"))
            docs.append(dict(
                id=repo_id * 100 + len(docs) + 1, kind="wiki-page",
                stable_key=f"wiki:{group['id']}:{key}", title=page["title"],
                content=page["content"], evidence=[],
            ))
        sections.append(dict(id=group["id"], title=group["title"], pages=pages))
    return dict(
        id=repo_id, name=name, display_name=name + " · DeepWiki 原文预览",
        document_count=len(docs), document_kinds={"wiki-page": len(docs)},
        wiki_navigation=dict(sections=sections), documents=docs, page=1,
        page_size=max(12, len(docs)), total=len(docs), total_pages=1,
    )


names = Path("/samples.txt").read_text(encoding="utf-8-sig").splitlines()
root = "/api/v1/repositories"
samples = {f"{root}/{i}": load_sample(i, name) for i, name in enumerate(names, 90001)}


@app.middleware("http")
async def compare(request, call_next):
    path = request.url.path
    response = await call_next(request)
    if request.method != "GET":
        return response
    if path in samples and response.status_code == 404:
        return JSONResponse(samples[path])
    if path == root and response.status_code == 200 and not request.query_params.get("q"):
        value = json.loads(b"".join([part async for part in response.body_iterator]))
        if not value["total"]:
            fields = ("id", "name", "display_name", "document_count", "document_kinds")
            value.update(repositories=[{k: x[k] for k in fields} for x in samples.values()],
                         total=len(samples), count=len(samples), total_pages=1)
        return JSONResponse(value)
    return response
