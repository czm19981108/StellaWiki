"""Ranking helpers shared by the M4 search API and tests."""


def hybrid_results(keyword: list[dict], semantic: list[dict], limit: int) -> list[dict]:
    """Merge two ranked lists using reciprocal-rank fusion."""
    merged: dict[int, dict] = {}
    for source, rows in (("keyword", keyword), ("semantic", semantic)):
        for rank, row in enumerate(rows, start=1):
            document_id = row["id"]
            if document_id not in merged:
                merged[document_id] = dict(row)
                merged[document_id]["score"] = 0.0
            item = merged[document_id]
            item[f"{source}_score"] = float(row["score"])
            item["score"] += 1 / (60 + rank)
    return sorted(merged.values(), key=lambda item: (-item["score"], item["id"]))[:limit]
