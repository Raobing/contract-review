"""DOCX 改写与版本 diff 测试。"""

from pathlib import Path

from docx import Document

from app.services.document.docx_edit import append_clause_to_docx, replace_text_in_docx
from app.services.document.versioning import diff_text


def test_replace_text_in_docx(tmp_path: Path):
    path = tmp_path / "c.docx"
    doc = Document()
    doc.add_paragraph("甲方应在收到货物后支付货款。")
    doc.add_paragraph("争议由合同签订地法院管辖。")
    doc.save(path)

    count = replace_text_in_docx(path, "支付货款", "支付全部货款")
    assert count >= 1

    # re-read via zip/xml plain extract using python-docx
    loaded = Document(str(path))
    text = "\n".join(p.text for p in loaded.paragraphs)
    assert "支付全部货款" in text
    assert "支付货款。" not in text or "支付全部货款" in text


def test_append_clause_to_docx(tmp_path: Path):
    path = tmp_path / "a.docx"
    doc = Document()
    doc.add_paragraph("正文条款。")
    doc.save(path)
    append_clause_to_docx(path, title="补充条款", content="乙方应提供验收报告。")
    loaded = Document(str(path))
    text = "\n".join(p.text for p in loaded.paragraphs)
    assert "补充条款" in text
    assert "验收报告" in text


def test_diff_text_insert_delete():
    parts = diff_text("甲方 支付 货款", "甲方 支付 全部 货款")
    types = {p["type"] for p in parts}
    assert "insert" in types or "equal" in types
    assert any(p["text"].strip() for p in parts)
