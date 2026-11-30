"""把长合同按条款切成可送入模型的片段，保证全文都被覆盖。"""

from __future__ import annotations

import re

_CLAUSE_BOUNDARY = re.compile(
    r"(?=(?:^|\n)\s*第[0-9０-９一二三四五六七八九十百千零〇两]+条)"
)


def split_contract_chunks(text: str, *, max_chars: int = 3500) -> list[str]:
    """按「第N条」聚合；单条或无条款标题时按窗口切，窗口之间保留少量重叠。"""
    raw = (text or "").strip()
    if not raw:
        return [""]
    limit = max(800, int(max_chars or 3500))
    if len(raw) <= limit:
        return [raw]

    parts = [part.strip() for part in _CLAUSE_BOUNDARY.split(raw) if part and part.strip()]
    if len(parts) <= 1:
        return _window(raw, limit)

    chunks: list[str] = []
    buf = ""
    for part in parts:
        if len(part) > limit:
            if buf:
                chunks.append(buf)
                buf = ""
            chunks.extend(_window(part, limit))
            continue
        if buf and len(buf) + 1 + len(part) > limit:
            chunks.append(buf)
            buf = part
        else:
            buf = f"{buf}\n{part}".strip()
    if buf:
        chunks.append(buf)
    return chunks or [raw]


def _window(text: str, limit: int) -> list[str]:
    overlap = min(200, max(0, limit // 10))
    step = max(1, limit - overlap)
    chunks: list[str] = []
    start = 0
    while start < len(text):
        chunks.append(text[start : start + limit])
        if start + limit >= len(text):
            break
        start += step
    return chunks
