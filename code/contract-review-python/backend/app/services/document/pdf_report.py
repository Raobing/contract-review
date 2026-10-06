"""审查报告 / 标注 PDF 生成（reportlab）。"""

from __future__ import annotations

import io
from typing import Any

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer


def _register_font() -> str:
    """尽量使用系统中文字体；失败则 Helvetica（中文会缺字但仍为合法 PDF）。"""
    candidates = [
        ("msyh", r"C:\Windows\Fonts\msyh.ttc"),
        ("simsun", r"C:\Windows\Fonts\simsun.ttc"),
        ("simhei", r"C:\Windows\Fonts\simhei.ttf"),
    ]
    for name, path in candidates:
        try:
            pdfmetrics.registerFont(TTFont(name, path))
            return name
        except Exception:
            continue
    return "Helvetica"


def build_review_report_pdf(
    *,
    contract_name: str,
    analysis: dict[str, Any],
    contract_id: int | None = None,
) -> bytes:
    font = _register_font()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=18 * mm, bottomMargin=18 * mm)
    styles = getSampleStyleSheet()
    title_style = styles["Title"]
    title_style.fontName = font
    body = styles["BodyText"]
    body.fontName = font
    heading = styles["Heading2"]
    heading.fontName = font

    story = []
    story.append(Paragraph(f"合同审查报告 #{contract_id or '-'}", title_style))
    story.append(Spacer(1, 8))
    story.append(Paragraph(f"合同：{contract_name or '未命名'}", body))
    story.append(Paragraph(f"总体风险：{analysis.get('overall_risk_level') or '未评估'}", body))
    story.append(Paragraph(f"摘要：{analysis.get('summary') or '无'}", body))
    story.append(Spacer(1, 10))
    story.append(Paragraph("争议/风险点", heading))

    points = analysis.get("dispute_points") or []
    if not points:
        story.append(Paragraph("暂无风险点。", body))
    for idx, dp in enumerate(points, 1):
        cite = dp.get("citation") or {}
        story.append(
            Paragraph(
                f"{idx}. [{dp.get('severity') or '中'}] {dp.get('title') or '未命名风险'}",
                body,
            )
        )
        story.append(Paragraph(f"原文：{(dp.get('original_clause') or '')[:500]}", body))
        story.append(Paragraph(f"理由：{(dp.get('dispute_rationale') or '')[:500]}", body))
        story.append(Paragraph(f"建议：{(dp.get('suggested_revision') or '')[:500]}", body))
        if cite:
            story.append(
                Paragraph(
                    f"引用：source_id={cite.get('source_id')} chunk_id={cite.get('chunk_id')} "
                    f"score={cite.get('hit_score')} version={cite.get('version')}",
                    body,
                )
            )
        story.append(Spacer(1, 6))

    citations = analysis.get("citations") or analysis.get("relevant_knowledge") or []
    if citations:
        story.append(Spacer(1, 8))
        story.append(Paragraph("检索依据", heading))
        for c in citations[:20]:
            story.append(
                Paragraph(
                    f"- {c.get('law') or c.get('title') or ''} "
                    f"(source_id={c.get('source_id')}, chunk_id={c.get('chunk_id')}, score={c.get('hit_score') or c.get('score')})",
                    body,
                )
            )

    doc.build(story)
    return buf.getvalue()


def build_annotation_pdf(
    *,
    contract_name: str,
    analysis: dict[str, Any],
    contract_id: int | None = None,
) -> bytes:
    """简化标注导出：每页列出风险标注与定位摘要。"""
    font = _register_font()
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    width, height = A4
    y = height - 30 * mm
    c.setFont(font, 14)
    c.drawString(20 * mm, y, f"PDF 风险标注导出 #{contract_id or '-'}")
    y -= 10 * mm
    c.setFont(font, 10)
    c.drawString(20 * mm, y, f"合同：{contract_name or '未命名'}")
    y -= 8 * mm
    points = analysis.get("dispute_points") or []
    if not points:
        c.drawString(20 * mm, y, "无标注项。")
    for idx, dp in enumerate(points, 1):
        if y < 30 * mm:
            c.showPage()
            c.setFont(font, 10)
            y = height - 30 * mm
        title = f"{idx}. [{dp.get('severity') or '中'}] {dp.get('title') or '风险'}"
        clause = (dp.get("original_clause") or "")[:180]
        note = (dp.get("suggested_revision") or dp.get("plain_language") or "")[:180]
        cite = dp.get("citation") or {}
        c.drawString(20 * mm, y, title[:90])
        y -= 6 * mm
        c.drawString(22 * mm, y, f"标注原文：{clause}"[:95])
        y -= 6 * mm
        c.drawString(22 * mm, y, f"处理建议：{note}"[:95])
        y -= 6 * mm
        if cite:
            c.drawString(
                22 * mm,
                y,
                f"依据：{cite.get('source_id')}/{cite.get('chunk_id')} score={cite.get('hit_score')}"[:95],
            )
            y -= 8 * mm
        else:
            y -= 4 * mm
    c.save()
    return buf.getvalue()
