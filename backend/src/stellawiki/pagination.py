def total_pages(total: int, page_size: int) -> int:
    return max(1, (total + page_size - 1) // page_size)


def effective_page_number(page: int, page_size: int, total: int) -> int:
    return min(page, total_pages(total, page_size))


def page_metadata(page: int, page_size: int, total: int) -> dict[str, int]:
    return {
        "page": page,
        "page_size": page_size,
        "total": total,
        "total_pages": total_pages(total, page_size),
    }
