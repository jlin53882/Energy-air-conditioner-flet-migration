"""Markdown（本專案報告用子集）→ PDF，使用 ReportLab 與系統已安裝的 CJK 字型（不打包、不下載字型）。

支援：#–###### 標題、段落、- 清單、> 引言、| 表格、![](圖片)、```math（mathtext 轉圖，失敗改文字）、``` 程式區塊、`行內碼`、**粗體**。
"""

from __future__ import annotations

from domain.number_format import display_scientific

import hashlib
import re
from html import escape
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont, TTFError
from reportlab.platypus import Image, KeepTogether, LongTable, PageBreak, Paragraph, Preformatted, SimpleDocTemplate, Spacer, TableStyle

from application.engineering.formula_image import STYLE_VERSION

from .figures import render_formula_png

FONT_CANDIDATES = (
    (str(Path.home() / ".local/share/fonts/wqy-zenhei.ttc"), 0),
    ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", 0),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 0),
    ("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc", 0),
    ("C:/Windows/Fonts/msjh.ttc", 0),
    ("/System/Library/Fonts/PingFang.ttc", 0),
)
FONT_NAME = "ReportCJK"
FALLBACK_NAME = "ReportFallback"
FALLBACK_CANDIDATES = ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "C:/Windows/Fonts/seguisym.ttf",
                       "C:/Windows/Fonts/segoeui.ttf", "/System/Library/Fonts/Supplemental/Arial Unicode.ttf")
_GLYPHS: dict[str, set[int]] = {}
UNRENDERABLE: dict[str, int] = {}


class PdfFontError(RuntimeError):
    """找不到可用的系統 CJK 字型。"""


def register_font() -> str:
    """註冊系統 CJK 字型。

回傳：
    字型檔路徑。

引發：
    PdfFontError：找不到字型時。"""
    if FONT_NAME in pdfmetrics.getRegisteredFontNames():
        return "已註冊"
    for path, index in FONT_CANDIDATES:
        if Path(path).is_file():
            try:
                font = TTFont(FONT_NAME, path, subfontIndex=index)
            except (TTFError, OSError):
                # 某些 TTC 只有 PostScript 輪廓，ReportLab 無法嵌入。
                continue
            pdfmetrics.registerFont(font)
            _GLYPHS[FONT_NAME] = set(font.face.charToGlyph)
            break
    else:
        raise PdfFontError("系統未安裝可用的 CJK 字型（請安裝 TrueType 版文泉驛正黑或微軟正黑體）；無法產生中文 PDF。")
    for index, fallback in enumerate(FALLBACK_CANDIDATES):
        if Path(fallback).is_file():
            name = f"{FALLBACK_NAME}{index}"
            try:
                font = TTFont(name, fallback)
            except (TTFError, OSError):
                # 某些 TTC 只有 PostScript 輪廓，ReportLab 無法嵌入。
                continue
            pdfmetrics.registerFont(font)
            _GLYPHS[name] = set(font.face.charToGlyph)
    return path


def _glyph_safe(text: str, markup: bool) -> str:
    """CJK 字型缺字（例如 − U+2212、ṁ）改用系統後備字型；兩者皆缺時以 □ 標示並計數（不默默刪除）。"""
    main = _GLYPHS.get(FONT_NAME, set())
    fallbacks = [(name, glyphs) for name, glyphs in _GLYPHS.items() if name != FONT_NAME]
    out = []
    for ch in text:
        code = ord(ch)
        if code < 128 or code in main:
            out.append(ch)
        else:
            fallback = next((name for name, glyphs in fallbacks if code in glyphs), None) if markup else None
            if fallback:
                out.append(f'<font name="{fallback}">{ch}</font>')
            elif ch == "\u2212":
                out.append("-")
            else:
                UNRENDERABLE[ch] = UNRENDERABLE.get(ch, 0) + 1
                out.append("□")
    return "".join(out)


def _styles() -> dict[str, ParagraphStyle]:
    """段落樣式。"""
    base = ParagraphStyle("base", fontName=FONT_NAME, fontSize=9.2, leading=13.5, alignment=TA_LEFT, wordWrap="CJK")
    sizes = {1: 17, 2: 14, 3: 12, 4: 10.5, 5: 10, 6: 9.5}
    st = {"p": base, "li": ParagraphStyle("li", parent=base, leftIndent=10, bulletIndent=2),
          "quote": ParagraphStyle("q", parent=base, textColor=colors.HexColor("#444444"), leftIndent=8, borderPadding=4,
                                  backColor=colors.HexColor("#f4f4f4")),
          "cell": ParagraphStyle("cell", parent=base, fontSize=7.4, leading=9.6),
          "cellh": ParagraphStyle("cellh", parent=base, fontSize=7.4, leading=9.6, textColor=colors.HexColor("#191919")),
          "code": ParagraphStyle("code", parent=base, fontSize=7.8, leading=10.5, backColor=colors.HexColor("#f6f6f6")),
          "mathtext": ParagraphStyle("mt", parent=base, fontSize=9, leftIndent=14, textColor=colors.HexColor("#1a3d7a"))}
    for level, size in sizes.items():
        st[f"h{level}"] = ParagraphStyle(f"h{level}", parent=base, fontSize=size, leading=size * 1.35, spaceBefore=6 if level > 2 else 10,
                                         spaceAfter=4, textColor=colors.HexColor("#191919"))
    return st


def _inline(text: str) -> str:
    """行內 Markdown → ReportLab mini-HTML。"""
    t = _glyph_safe(escape(display_scientific(text), quote=False), markup=True)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"`([^`]+)`", r'<font color="#7a2e00">\1</font>', t)
    return t


def markdown_to_pdf(markdown: str, pdf_path: Path, *, base_dir: Path, title: str, work_dir: Path,
                    landscape_mode: bool = False) -> dict[str, int]:
    """轉換並寫出 PDF。

參數：
    markdown: Markdown 內容。
    pdf_path: 輸出 PDF。
    base_dir: 圖片相對路徑的基準目錄。
    title: PDF 標題。
    work_dir: 公式圖暫存目錄。
    landscape_mode: 橫向頁面（寬表格）。

回傳：
    統計（公式圖數、文字公式數、圖片數、缺圖數、表格數）。"""
    register_font()
    st = _styles()
    pagesize = landscape(A4) if landscape_mode else A4
    doc = SimpleDocTemplate(str(pdf_path), pagesize=pagesize, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm,
                            bottomMargin=14 * mm, title=title, author="工程模型第一階段（自動產生）")
    width = pagesize[0] - 28 * mm
    story: list = []
    stats = {"formula_images": 0, "formula_text": 0, "images": 0, "missing_images": 0, "tables": 0, "unrenderable_chars": 0}
    UNRENDERABLE.clear()
    lines = markdown.splitlines()
    i = 0
    work_dir.mkdir(parents=True, exist_ok=True)
    while i < len(lines):
        line = lines[i]
        if line.startswith("```"):
            kind = line[3:].strip()
            block = []
            i += 1
            while i < len(lines) and not lines[i].startswith("```"):
                block.append(lines[i])
                i += 1
            i += 1
            if kind == "math":
                latex = " ".join(block).strip()
                png = work_dir / f"{STYLE_VERSION}_{hashlib.sha1(latex.encode('utf-8')).hexdigest()[:16]}.png"
                if png.exists() or render_formula_png(latex, png):
                    img = Image(str(png))
                    scale = min(1.0, width * 0.9 / img.drawWidth) * 0.5
                    img.drawWidth, img.drawHeight = img.drawWidth * scale, img.drawHeight * scale
                    img.hAlign = "LEFT"
                    story.append(img)
                    stats["formula_images"] += 1
                else:
                    story.append(Paragraph(_inline(latex), st["mathtext"]))
                    stats["formula_text"] += 1
            else:
                story.append(Preformatted(_glyph_safe("\n".join(block), markup=False), st["code"]))
            continue
        if line.startswith("|") and i + 1 < len(lines) and re.match(r"^\|(-+\|)+$", lines[i + 1].replace(" ", "")):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                if not re.match(r"^\|(-+\|)+$", lines[i].replace(" ", "")):
                    rows.append([x.strip() for x in lines[i].strip().strip("|").split("|")])
                i += 1
            story.append(_table(rows, width, st))
            stats["tables"] += 1
            continue
        m = re.match(r"^(#{1,6}) (.*)$", line)
        if m:
            level = len(m.group(1))
            if level == 2 and story:
                story.append(Spacer(1, 4))
            story.append(Paragraph(_inline(m.group(2)), st[f"h{level}"]))
            i += 1
            continue
        m = re.match(r"^!\[(.*?)\]\((.*?)\)$", line.strip())
        if m:
            path = (base_dir / m.group(2)).resolve()
            if path.is_file():
                img = Image(str(path))
                scale = min(width / img.drawWidth, 120 * mm / img.drawHeight)
                img.drawWidth, img.drawHeight = img.drawWidth * scale, img.drawHeight * scale
                story.append(KeepTogether([img, Paragraph(_inline(m.group(1)), st["cell"])]))
                stats["images"] += 1
            else:
                story.append(Paragraph(f"（缺圖：{escape(m.group(2))}）", st["quote"]))
                stats["missing_images"] += 1
            i += 1
            continue
        if line.startswith("> "):
            story.append(Paragraph(_inline(line[2:]), st["quote"]))
            story.append(Spacer(1, 3))
        elif re.match(r"^\s*(- |\d+\. )", line):
            text = re.sub(r"^\s*(- |\d+\. )", "", line)
            bullet = "•" if line.lstrip().startswith("- ") else line.strip().split(" ")[0]
            story.append(Paragraph(_inline(text), st["li"], bulletText=bullet))
        elif line.strip() == "\\pagebreak":
            story.append(PageBreak())
        elif line.strip():
            story.append(Paragraph(_inline(line), st["p"]))
        else:
            story.append(Spacer(1, 3))
        i += 1
    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    stats["unrenderable_chars"] = sum(UNRENDERABLE.values())
    return stats


def _table(rows: list[list[str]], width: float, st: dict[str, ParagraphStyle]) -> LongTable:
    """表格（欄寬依內容長度分配，自動換行）。"""
    ncol = max(len(r) for r in rows)
    rows = [r + [""] * (ncol - len(r)) for r in rows]
    weights = []
    for j in range(ncol):
        longest = max(min(len(r[j]), 60) for r in rows)
        weights.append(max(longest, 4) ** 0.8)
    total = sum(weights)
    col_widths = [width * w / total for w in weights]
    data = [[Paragraph(_inline(x), st["cellh"] if k == 0 else st["cell"]) for x in r] for k, r in enumerate(rows)]
    t = LongTable(data, colWidths=col_widths, repeatRows=1)
    t.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c8c8c8")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef2f8")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]))
    return t


def _footer(canvas, doc) -> None:
    """頁碼與聲明頁尾。"""
    canvas.saveState()
    canvas.setFont(FONT_NAME, 7)
    canvas.setFillColor(colors.HexColor("#777777"))
    canvas.drawString(14 * mm, 8 * mm, "理論工程建模與計算驗證（非實機性能認證）")
    canvas.drawRightString(doc.pagesize[0] - 14 * mm, 8 * mm, f"第 {doc.page} 頁")
    canvas.restoreState()
