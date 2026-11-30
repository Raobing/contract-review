from __future__ import annotations

from typing import Any, Iterable


def normalize_page(page: int | None = 1, page_size: int | None = 20, *, default_size: int = 20, max_size: int = 100) -> tuple[int, int]:
    current = max(1, int(page or 1))
    size = max(1, min(int(page_size or default_size), max_size))
    return current, size


def page_result(
    items: Iterable[Any],
    *,
    total: int,
    page: int,
    page_size: int,
    page_size_key: str = "pageSize",
) -> dict[str, Any]:
    return {
        "items": list(items),
        "total": int(total or 0),
        "page": int(page),
        page_size_key: int(page_size),
    }
