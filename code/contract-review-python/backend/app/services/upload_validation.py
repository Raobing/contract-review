"""合同上传：大小、扩展名、MIME 与魔数校验。"""

from __future__ import annotations

import zipfile
from pathlib import Path

from fastapi import HTTPException, UploadFile

from app.config import get_settings


def max_upload_bytes() -> int:
    return max(1, int(get_settings().max_upload_mb or 20)) * 1024 * 1024


def stream_upload_to_path(file: UploadFile, dest: Path) -> int:
    """流式写入并限制大小；超限或失败时删除 dest。"""
    limit = max_upload_bytes()
    total = 0
    chunk_size = 256 * 1024
    try:
        with dest.open("wb") as out:
            while True:
                chunk = file.file.read(chunk_size)
                if not chunk:
                    break
                total += len(chunk)
                if total > limit:
                    raise HTTPException(
                        status_code=413,
                        detail=f"文件超过最大允许大小 {get_settings().max_upload_mb}MB。",
                    )
                out.write(chunk)
    except Exception:
        if dest.exists():
            dest.unlink(missing_ok=True)
        raise
    return total


def validate_uploaded_file(dest: Path, ext: str, content_type: str | None) -> None:
    ext = ext.lower()
    if not dest.exists():
        raise HTTPException(status_code=400, detail="上传文件无效。")
    size = dest.stat().st_size
    if size == 0:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="空文件不允许上传。")

    head = dest.read_bytes()[:8]
    if ext == ".pdf":
        if not head.startswith(b"%PDF"):
            dest.unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail="PDF 文件头校验失败。")
        if content_type and "pdf" not in content_type.lower():
            pass  # 魔数为准
    elif ext == ".docx":
        if not head.startswith(b"PK"):
            dest.unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail="DOCX 文件必须是有效的 ZIP 结构。")
        try:
            with zipfile.ZipFile(dest, "r") as zf:
                if "[Content_Types].xml" not in zf.namelist():
                    raise ValueError("missing content types")
        except Exception:
            dest.unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail="DOCX 结构校验失败。")
    elif ext == ".txt":
        raw = dest.read_bytes()
        if len(raw) > max_upload_bytes():
            dest.unlink(missing_ok=True)
            raise HTTPException(status_code=413, detail="文本文件过大。")
        try:
            raw.decode("utf-8")
        except UnicodeDecodeError:
            dest.unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail="TXT 文件必须是 UTF-8 编码。")
    else:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"UNSUPPORTED_FILE_TYPE:{ext}")
