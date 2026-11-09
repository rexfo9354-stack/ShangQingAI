"""报告 PDF 导出（§19.3 扩展）：Markdown → PDF（reportlab）。

无浏览器依赖的服务端渲染：覆盖报告常用语法（标题/段落/列表/表格/引用/加粗/代码）。
中文依赖系统字体：按候选路径注册首个可用 CJK 字体（Windows 微软雅黑/宋体、Linux Noto、macOS 苹方），
找不到中文字体时降级 Helvetica（中文可能显示为方框，接口仍可用）。
"""

from __future__ import annotations

import io
import re
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

_FONT_CANDIDATES = [
    ("CJK", "C:/Windows/Fonts/msyh.ttc"),        # Windows 微软雅黑
    ("CJK", "C:/Windows/Fonts/simsun.ttc"),      # Windows 宋体
    ("CJK", "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),  # Debian/Ubuntu
    ("CJK", "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc"),       # Alpine/Arch
    ("CJK", "/System/Library/Fonts/PingFang.ttc"),                      # macOS
]
_BOLD_CANDIDATES = [
    ("CJK-Bold", "C:/Windows/Fonts/msyhbd.ttc"),
    ("CJK-Bold", "C:/Windows/Fonts/simbd.ttf"),
    ("CJK-Bold", "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"),
    ("CJK-Bold", "/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc"),
    ("CJK-Bold", "/System/Library/Fonts/PingFang.ttc"),
]
_font_family: str | None = None


def _register_fonts() -> str:
    """注册首个可用字体；返回段落可用字体名（含 <b> 映射）。"""
    global _font_family
    if _font_family:
        return _font_family
    regular = bold = None
    for name, path in _FONT_CANDIDATES:
        if Path(path).is_file():
            pdfmetrics.registerFont(TTFont(name, path, subfontIndex=0))
            regular = name
            break
    for name, path in _BOLD_CANDIDATES:
        if Path(path).is_file():
            pdfmetrics.registerFont(TTFont(name, path, subfontIndex=0))
            bold = name
            break
    if regular:
        pdfmetrics.registerFontFamily(regular, normal=regular, bold=bold or regular,
                                      italic=regular, boldItalic=bold or regular)
        _font_family = regular
    else:
        _font_family = "Helvetica"
    return _font_family


def _styles(font: str) -> dict[str, ParagraphStyle]:
    base = dict(fontName=font, leading=16, textColor=colors.HexColor("#1f2329"))
    return {
        "h1": ParagraphStyle("h1", fontSize=20, spaceAfter=8, spaceBefore=4, **base),
        "h2": ParagraphStyle("h2", fontSize=15, spaceBefore=14, spaceAfter=6,
                             textColor=colors.HexColor("#4a5568"), **{k: v for k, v in base.items() if k != "textColor"}),
        "h3": ParagraphStyle("h3", fontSize=12.5, spaceBefore=10, spaceAfter=4, **base),
        "body": ParagraphStyle("body", fontSize=10.5, spaceAfter=5, **base),
        "bullet": ParagraphStyle("bullet", fontSize=10.5, spaceAfter=3, leftIndent=14,
                                 bulletIndent=4, **base),
        "quote": ParagraphStyle("quote", fontSize=10, spaceAfter=5, leftIndent=10,
                                textColor=colors.HexColor("#718096"),
                                **{k: v for k, v in base.items() if k != "textColor"}),
        "cell": ParagraphStyle("cell", fontSize=9.5, leading=13, **{k: v for k, v in base.items() if k != "leading"}),
    }


def _inline(text: str) -> str:
    """转义 XML 后还原少量行内标记：**加粗**、`代码`。"""
    esc = (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
    esc = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", esc)
    esc = re.sub(r"`([^`]+)`", r'<font face="Courier">\1</font>', esc)
    esc = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r'<link href="\2"><u>\1</u></link>', esc)
    return esc


def _split_row(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _is_separator(cells: list[str]) -> bool:
    return all(re.fullmatch(r":?-{2,}:?", c or "") for c in cells)


def markdown_to_pdf(title: str, md: str) -> bytes:
    font = _register_fonts()
    st = _styles(font)
    story: list = [Paragraph(_inline(title or "竞品情报报告"), st["h1"]), Spacer(1, 4 * mm)]
    lines = (md or "").splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].rstrip()
        if not line.strip():
            story.append(Spacer(1, 2 * mm))
            i += 1
            continue
        if line.lstrip().startswith("|"):                       # 表格块
            rows: list[list[str]] = []
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                cells = _split_row(lines[i])
                if not _is_separator(cells):
                    rows.append(cells)
                i += 1
            if rows:
                width = max(len(r) for r in rows)
                data = [[Paragraph(_inline(c), st["cell"]) for c in r + [""] * (width - len(r))]
                        for r in rows]
                tbl = Table(data, repeatRows=1)
                tbl.setStyle(TableStyle([
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f1f5f9")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]))
                story.extend([tbl, Spacer(1, 3 * mm)])
            continue
        m = re.match(r"^(#{2,6})\s+(.*)$", line)
        if m:
            level = min(len(m.group(1)), 3)
            story.append(Paragraph(_inline(m.group(2)), st[f"h{level}"]))
        elif re.match(r"^\s*[-*+]\s+", line):
            story.append(Paragraph(_inline(re.sub(r"^\s*[-*+]\s+", "", line)),
                                   st["bullet"], bulletText="•"))
        elif re.match(r"^\s*\d+[.)]\s+", line):
            num, rest = re.match(r"^\s*(\d+)[.)]\s+(.*)$", line).groups()  # type: ignore[union-attr]
            story.append(Paragraph(_inline(rest), st["bullet"], bulletText=f"{num}."))
        elif line.lstrip().startswith(">"):
            story.append(Paragraph(_inline(line.lstrip()[1:].strip()), st["quote"]))
        elif line.strip() == "---":
            story.append(Spacer(1, 2 * mm))
        else:
            story.append(Paragraph(_inline(line), st["body"]))
        i += 1
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm,
                            topMargin=18 * mm, bottomMargin=18 * mm,
                            title=title or "竞品情报报告")
    doc.build(story)
    return buf.getvalue()
