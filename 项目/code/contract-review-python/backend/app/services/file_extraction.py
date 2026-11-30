from __future__ import annotations

from pathlib import Path


class ExtractError(Exception):
    def __init__(self, message: str, code: str = "EXTRACT_ERROR", scan_info=None):
        super().__init__(message)
        self.code = code
        self.scan_info = scan_info


def extract_text_from_file(file_path: str) -> str:
    path = Path(file_path)
    if not path.exists():
        raise ExtractError(f"文件不存在: {file_path}", code="FILE_NOT_FOUND")

    ext = path.suffix.lower()
    if ext == ".docx":
        from docx import Document

        doc = Document(str(path))
        text = "\n".join(p.text for p in doc.paragraphs if p.text and p.text.strip())
    elif ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        pages = []
        for page in reader.pages:
            pages.append(page.extract_text() or "")
        text = "\n".join(pages)
        if len(text.replace(" ", "").strip()) < 40:
            raise ExtractError(
                "检测到疑似扫描件 PDF，当前无法抽取有效正文。",
                code="SCANNED_PDF",
                scan_info={"pages": len(reader.pages)},
            )
    elif ext == ".txt":
        text = path.read_text(encoding="utf-8", errors="ignore")
    else:
        raise ExtractError(f"不支持的文件类型: {ext}", code="UNSUPPORTED_FILE_TYPE")

    if not text or not text.strip():
        raise ExtractError("未能抽取到合同正文。", code="EMPTY_TEXT")
    return text


def wrap_contract_content(text: str, max_chars: int = 28000) -> str:
    cleaned = str(text or "").strip()
    if len(cleaned) <= max_chars:
        return cleaned
    return cleaned[:max_chars] + "\n\n[正文已截断]"
