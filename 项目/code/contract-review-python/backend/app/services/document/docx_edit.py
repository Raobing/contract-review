"""DOCX 文本替换：对齐 业务模型 docxEdit.js（跨 w:t run 匹配）。"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path
from typing import Iterable


class DocxEditError(Exception):
    def __init__(self, code: str, message: str = ""):
        self.code = code
        super().__init__(message or code)


def escape_xml_text(text: str) -> str:
    return (
        str(text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def unescape_xml_text(text: str) -> str:
    return (
        str(text or "")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&quot;", '"')
        .replace("&apos;", "'")
        .replace("&amp;", "&")
    )


def normalize_for_docx_match(text: str) -> tuple[str, list[int]]:
    normalized: list[str] = []
    index_map: list[int] = []
    for index, ch in enumerate(str(text or "")):
        ch = (
            ch.replace("“", '"')
            .replace("”", '"')
            .replace("‘", "'")
            .replace("’", "'")
            .replace("：", ":")
            .replace("，", ",")
            .replace("。", ".")
        )
        if ch.isspace():
            continue
        normalized.append(ch)
        index_map.append(index)
    return "".join(normalized), index_map


def find_docx_text_range(full_text: str, candidate: str) -> dict[str, int] | None:
    exact = full_text.find(candidate)
    if exact >= 0:
        return {"start": exact, "end": exact + len(candidate)}

    norm_full, index_map = normalize_for_docx_match(full_text)
    norm_candidate, _ = normalize_for_docx_match(candidate)
    if not norm_candidate:
        return None
    idx = norm_full.find(norm_candidate)
    if idx < 0:
        return None
    start = index_map[idx]
    end = index_map[idx + len(norm_candidate) - 1] + 1
    return {"start": start, "end": end}


def replace_text_in_xml_runs(xml: str, candidate: str, suggested_text: str) -> tuple[str, bool]:
    pattern = re.compile(r"<w:t\b([^>]*)>([\s\S]*?)</w:t>")
    runs = []
    full_text = ""
    for match in pattern.finditer(xml):
        decoded = unescape_xml_text(match.group(2))
        runs.append(
            {
                "match_start": match.start(),
                "match_end": match.end(),
                "attrs": match.group(1),
                "raw_text": match.group(2),
                "text": decoded,
                "start": len(full_text),
                "end": len(full_text) + len(decoded),
            }
        )
        full_text += decoded

    rng = find_docx_text_range(full_text, candidate)
    if not rng:
        return xml, False

    inserted = False
    safe_suggestion = re.sub(r"\r?\n+", " ", str(suggested_text or ""))
    parts: list[str] = []
    cursor = 0
    for run in runs:
        parts.append(xml[cursor : run["match_start"]])
        cursor = run["match_end"]
        if run["end"] <= rng["start"] or run["start"] >= rng["end"]:
            parts.append(f"<w:t{run['attrs']}>{run['raw_text']}</w:t>")
            continue
        overlap_start = max(rng["start"], run["start"]) - run["start"]
        overlap_end = min(rng["end"], run["end"]) - run["start"]
        before = run["text"][:overlap_start]
        after = run["text"][overlap_end:]
        next_text = ""
        if not inserted:
            next_text = before + safe_suggestion
            inserted = True
        if run["end"] >= rng["end"]:
            next_text += after
        attrs = run["attrs"]
        if (next_text[:1].isspace() or next_text[-1:].isspace()) and "xml:space=" not in attrs:
            attrs = f'{attrs} xml:space="preserve"'
        parts.append(f"<w:t{attrs}>{escape_xml_text(next_text)}</w:t>")
    parts.append(xml[cursor:])
    return "".join(parts), True


def normalize_replacement_candidates(original_text: str, original_candidates: Iterable[str] | None = None) -> list[str]:
    candidates = [original_text, *(original_candidates or [])]
    cleaned = [str(item or "").strip() for item in candidates if str(item or "").strip()]
    seen: set[str] = set()
    result = []
    for candidate in cleaned:
        key, _ = normalize_for_docx_match(candidate)
        if not key or key in seen:
            continue
        seen.add(key)
        result.append(candidate)
    return result


def replace_text_in_docx(
    file_path: str | Path,
    original_text: str,
    suggested_text: str,
    original_candidates: list[str] | None = None,
) -> int:
    path = Path(file_path)
    if not path.exists():
        raise DocxEditError("FILE_NOT_FOUND", "DOCX 文件不存在")

    with zipfile.ZipFile(path, "r") as zin:
        entries = {name: zin.read(name) for name in zin.namelist()}

    escaped_suggestion = escape_xml_text(suggested_text)
    candidates = normalize_replacement_candidates(original_text, original_candidates)
    replacements = 0
    updated_entries: dict[str, bytes] = {}

    for name, raw in entries.items():
        if not re.match(r"^word/.*\.xml$", name):
            continue
        xml = raw.decode("utf-8")
        updated = False
        for candidate in candidates:
            escaped_original = escape_xml_text(candidate)
            exact_count = xml.count(escaped_original)
            if exact_count > 0:
                xml = xml.replace(escaped_original, escaped_suggestion)
                replacements += exact_count
                updated = True
                break
            new_xml, replaced = replace_text_in_xml_runs(xml, candidate, suggested_text)
            if replaced:
                xml = new_xml
                replacements += 1
                updated = True
                break
        if updated:
            updated_entries[name] = xml.encode("utf-8")

    if replacements == 0:
        raise DocxEditError("DOCX_EXACT_TEXT_NOT_FOUND", "未能在 DOCX 源文件中精确匹配原文")

    tmp = path.with_suffix(path.suffix + ".tmp")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for name, raw in entries.items():
            zout.writestr(name, updated_entries.get(name, raw))
    tmp.replace(path)
    return replacements


def append_clause_to_docx(file_path: str | Path, *, title: str | None, content: str) -> None:
    path = Path(file_path)
    with zipfile.ZipFile(path, "r") as zin:
        entries = {name: zin.read(name) for name in zin.namelist()}
    key = "word/document.xml"
    if key not in entries:
        raise DocxEditError("DOCX_STRUCTURE", "DOCX 文件结构异常，无法找到 document.xml")
    document_xml = entries[key].decode("utf-8")
    title_para = ""
    if title:
        title_para = (
            f'<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
            f'<w:r><w:rPr><w:b/></w:rPr><w:t xml:space="preserve">{escape_xml_text(title)}</w:t></w:r></w:p>'
        )
    content_paras = "".join(
        f'<w:p><w:r><w:t xml:space="preserve">{escape_xml_text(line)}</w:t></w:r></w:p>'
        for line in str(content).splitlines()
        if line is not None
    )
    insert_xml = f"{title_para}{content_paras}"
    if "</w:body>" not in document_xml:
        raise DocxEditError("DOCX_STRUCTURE", "DOCX 缺少 body 节点")
    document_xml = document_xml.replace("</w:body>", f"{insert_xml}</w:body>", 1)
    entries[key] = document_xml.encode("utf-8")
    tmp = path.with_suffix(path.suffix + ".tmp")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for name, raw in entries.items():
            zout.writestr(name, raw)
    tmp.replace(path)


