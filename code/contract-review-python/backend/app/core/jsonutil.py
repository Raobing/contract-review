from __future__ import annotations

import json
from typing import Any


def parse_json_field(raw: Any, fallback: Any = None) -> Any:
    if raw is None:
        return fallback
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(raw)
    except Exception:
        return fallback


def dumps_json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False)
