#!/usr/bin/env python3
"""Find the source fact numbered F1 in a published wiki page (including .22)."""

import argparse
import json
import re
from urllib.parse import unquote, urlencode, urlparse
from urllib.request import urlopen


def fetch(api_base: str, repository_id: int, **params: object) -> dict:
    url = f"{api_base.rstrip('/')}/repositories/{repository_id}?{urlencode(params)}"
    with urlopen(url, timeout=30) as response:
        return json.load(response)


def main() -> None:
    parser = argparse.ArgumentParser(description="查询当前 Wiki 页面的 [F1] 原始事实")
    parser.add_argument("api_base", help="例如 http://12.103.47.193:30800/api/v1")
    parser.add_argument("wiki_url", help="浏览器中当前 Wiki 详情页的完整地址")
    args = parser.parse_args()
    match = re.search(r"/repositories/(\d+)/wiki/([^/]+)/([^/]+)$",
                      urlparse(args.wiki_url).path.rstrip("/"))
    if match is None:
        parser.error("Wiki 地址应包含 /repositories/仓库ID/wiki/章节ID/页面ID")
    repository_id = int(match[1])
    section_id, page_id = unquote(match[2]), unquote(match[3])

    detail = fetch(args.api_base, repository_id, kind="wiki-page", page=1, page_size=1)
    page = next((page for section in detail["wiki_navigation"]["sections"]
                 if section["id"] == section_id
                 for page in section["pages"] if page["id"] == page_id), None)
    if page is None:
        parser.error("未找到指定 Wiki 页面；请核对浏览器地址中的章节和页面 ID")
    kind = page["document_kinds"][0]
    candidates = []
    page_number = 1
    while True:
        batch = fetch(args.api_base, repository_id, kind=kind,
                      page=page_number, page_size=100)
        candidates.extend(batch["documents"])
        if page_number >= batch["total_pages"]:
            break
        page_number += 1
    if not candidates:
        parser.error(f"事实类型 {kind} 没有已发布文档")

    terms = set(re.findall(r"[A-Za-z][A-Za-z0-9_.-]{2,}|[\u4e00-\u9fff]{2,}",
                           f"{page['title']} {page['objective']}".lower()))
    candidates.sort(key=lambda item: (
        -sum(term in f"{item['title']} {item['content']}".lower() for term in terms),
        item["stable_key"],
    ))
    fact = candidates[0]
    print(f"快照 Commit：{detail.get('commit_id') or detail.get('last_commit') or '未知'}")
    print(f"[F1] {fact['title']}\n类型：{fact['kind']}\n索引键：{fact['stable_key']}")
    print(f"\n事实原文：\n{fact['content']}")
    print("\n源码位置：")
    for item in fact.get("evidence", [])[:8]:
        print(f"- {item.get('path')}:{item.get('line_start') or '?'}"
              + (f"-{item['line_end']}" if item.get("line_end") else ""))
    if not fact.get("evidence"):
        print("- 无行级证据")


if __name__ == "__main__":
    main()
