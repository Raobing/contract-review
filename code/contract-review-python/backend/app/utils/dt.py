"""时区无关的 UTC 时间辅助（避免 datetime.utcnow deprecation）。"""

from __future__ import annotations

from datetime import datetime, timezone


def utc_now() -> datetime:
    """返回 naive UTC datetime，兼容现有无时区 DateTime 列。"""
    return datetime.now(timezone.utc).replace(tzinfo=None)
