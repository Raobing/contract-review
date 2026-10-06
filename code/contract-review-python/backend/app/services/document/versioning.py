"""合同版本快照与文本 diff。"""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Contract, ContractVersion
from app.services.file_extraction import ExtractError, extract_text_from_file


def diff_text(before: str, after: str) -> list[dict[str, str]]:
    before_parts = re_split_keep(str(before or ""))
    after_parts = re_split_keep(str(after or ""))
    rows = [[0] * (len(after_parts) + 1) for _ in range(len(before_parts) + 1)]
    for i in range(len(before_parts) - 1, -1, -1):
        for j in range(len(after_parts) - 1, -1, -1):
            if before_parts[i] == after_parts[j]:
                rows[i][j] = rows[i + 1][j + 1] + 1
            else:
                rows[i][j] = max(rows[i + 1][j], rows[i][j + 1])

    changes: list[dict[str, str]] = []
    i = j = 0
    while i < len(before_parts) and j < len(after_parts):
        if before_parts[i] == after_parts[j]:
            changes.append({"type": "equal", "text": before_parts[i]})
            i += 1
            j += 1
        elif rows[i + 1][j] >= rows[i][j + 1]:
            changes.append({"type": "delete", "text": before_parts[i]})
            i += 1
        else:
            changes.append({"type": "insert", "text": after_parts[j]})
            j += 1
    while i < len(before_parts):
        changes.append({"type": "delete", "text": before_parts[i]})
        i += 1
    while j < len(after_parts):
        changes.append({"type": "insert", "text": after_parts[j]})
        j += 1
    return [item for item in changes if item.get("text")]


def re_split_keep(text: str) -> list[str]:
    import re

    parts = re.split(r"(\s+)", text)
    return [p for p in parts if p != ""]


def create_contract_version_snapshot(db: Session, contract: Contract, source_action: str = "replace-text", *, user_id: int | None = None) -> dict[str, Any]:
    latest = db.execute(
        select(func.max(ContractVersion.version_no)).where(ContractVersion.contract_id == contract.id)
    ).scalar_one()
    version_no = int(latest or 0) + 1
    src = Path(contract.storage_path)
    ext = src.suffix.lower() or ".docx"
    settings = get_settings()
    snapshot_dir = Path(settings.uploads_dir) / "versions"
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    snapshot_path = snapshot_dir / f"{contract.id}-v{version_no}-{uuid.uuid4().hex}{ext}"
    if src.exists():
        shutil.copy2(src, snapshot_path)
    plain_text = ""
    try:
        if src.exists():
            plain_text = extract_text_from_file(str(src))
    except ExtractError:
        plain_text = ""

    row = ContractVersion(
        contract_id=contract.id,
        version_no=version_no,
        source_action=source_action,
        storage_path=str(snapshot_path),
        content_text=plain_text,
        created_by=user_id or contract.user_id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {
        "id": row.id,
        "version_no": row.version_no,
        "source_action": getattr(row, "source_action", source_action),
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }
