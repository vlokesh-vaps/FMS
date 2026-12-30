"""Advanced Office <-> PDF conversion engines and rich result previews.

Covers all non-PDF-to-Word conversion scenarios with pure-Python high-fidelity rendering
(no LibreOffice requirement on Windows/headless hosts):
1. Word (DOCX) -> PDF: preserves headings, bold/italic/colors, subscripts/superscripts,
   bullets, embedded images, page breaks, and bordered/shaded multi-page tables.
2. Excel (XLSX) -> PDF: renders styled grids with header shading, borders, wrapped cells,
   auto-width/fit-to-columns/fit-to-page scaling, and multi-page pagination.
3. PowerPoint (PPTX) -> PDF: preserves slide dimensions, backgrounds, shapes, positioned
   text frames, tables, and embedded images.
4. PDF -> Excel (XLSX): lattice + whitespace column clustering, numeric type parsing,
   header styling, auto column widths, optional merged sheet, and preview HTML.
5. PDF -> PowerPoint (PPTX): Smart Hybrid mode (editable text boxes + PowerPoint tables +
   high-DPI baked diagrams/images) or Visual mode, plus slide preview data.
"""

from __future__ import annotations

import base64
import html
import io
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import pymupdf as fitz
from PIL import Image

from .pdf_ops import PdfOperationError, PdfResult, _open, parse_page_ranges
from .pdf_to_docx_advanced import _detect_diagram_regions


def _paper_dims(page_size: str, orientation: str) -> tuple[float, float]:
    sizes = {"a4": (595.0, 842.0), "letter": (612.0, 792.0)}
    w, h = sizes.get((page_size or "a4").lower(), (595.0, 842.0))
    if (orientation or "portrait").lower() == "landscape" and h > w:
        w, h = h, w
    return w, h


def _safe_rgb_from_hex(hex_str: str | None, default: tuple[float, float, float] = (0.12, 0.14, 0.18)) -> tuple[float, float, float]:
    if not hex_str:
        return default
    s = hex_str.strip().lstrip("#")
    if len(s) == 8:
        s = s[2:]
    if len(s) != 6:
        return default
    try:
        return tuple(int(s[i : i + 2], 16) / 255.0 for i in (0, 2, 4))
    except ValueError:
        return default


def _wrap_text_lines(text: str, fontname: str, fontsize: float, max_width: float) -> list[str]:
    """Word-wrap text using PyMuPDF's actual font metrics."""
    if not text:
        return [""]
    lines: list[str] = []
    for raw_line in text.splitlines() or [""]:
        words = raw_line.split(" ")
        current = ""
        for word in words:
            candidate = f"{current} {word}".strip() if current else word
            if fitz.get_text_length(candidate, fontname=fontname, fontsize=fontsize) <= max_width:
                current = candidate
            else:
                if current:
                    lines.append(current)
                    current = word
                else:
                    # Break very long unspaced token
                    chunk = ""
                    for ch in word:
                        if fitz.get_text_length(chunk + ch, fontname=fontname, fontsize=fontsize) <= max_width:
                            chunk += ch
                        else:
                            if chunk:
                                lines.append(chunk)
                            chunk = ch
                    current = chunk
        if current or not raw_line:
            lines.append(current)
    return lines or [""]


def _fitz_font(bold: bool = False, italic: bool = False) -> str:
    if bold and italic:
        return "hebi"
    if bold:
        return "hebo"
    if italic:
        return "heit"
    return "helv"


# ---------------------------------------------------------------------------
# 1. Word (DOCX) -> PDF
# ---------------------------------------------------------------------------

def docx_to_pdf_advanced(
    data: bytes,
    page_size: str = "a4",
    orientation: str = "portrait",
    margin: float = 42.0,
    ai_enhance: bool = True,
) -> PdfResult:
    try:
        from docx import Document
        from docx.oxml.ns import qn
        from docx.table import Table
        from docx.text.paragraph import Paragraph
    except ImportError as exc:
        raise PdfOperationError("Word conversion requires python-docx") from exc

    doc = Document(io.BytesIO(data))
    pw, ph = _paper_dims(page_size, orientation)
    m = max(20.0, min(float(margin), 84.0))
    content_w = pw - 2 * m

    # Map embedded image relationships
    rel_images: dict[str, bytes] = {}
    for rel_id, rel in doc.part.rels.items():
        if "image" in rel.reltype:
            try:
                rel_images[rel_id] = rel.target_part.blob
            except Exception:
                continue

    out = fitz.open()
    page = out.new_page(width=pw, height=ph)
    y = m
    stats = {"pages_rendered": 1, "tables_rendered": 0, "images_rendered": 0, "ai_enhanced": ai_enhance}

    def new_page() -> None:
        nonlocal page, y
        page = out.new_page(width=pw, height=ph)
        y = m
        stats["pages_rendered"] += 1

    def ensure_space(needed: float) -> None:
        if y + needed > ph - m:
            new_page()

    def render_paragraph(p: Paragraph) -> None:
        nonlocal y
        # Explicit page breaks inside paragraph XML
        if p._p.xpath('.//w:br[@w:type="page"]') and y > m + 10:
            new_page()

        # Render embedded drawings/images inside runs first
        for blip in p._p.xpath(".//a:blip"):
            embed_id = blip.get(qn("r:embed"))
            if embed_id and embed_id in rel_images:
                try:
                    img_bytes = rel_images[embed_id]
                    with Image.open(io.BytesIO(img_bytes)) as im:
                        iw, ih = im.size
                    if iw > 0 and ih > 0:
                        max_h = min(ph - 2 * m - 12, 340.0)
                        scale = min(content_w / iw, max_h / ih, 1.0)
                        dw, dh = iw * scale, ih * scale
                        ensure_space(dh + 8)
                        x0 = m + (content_w - dw) / 2.0
                        page.insert_image(fitz.Rect(x0, y, x0 + dw, y + dh), stream=img_bytes)
                        y += dh + 8
                        stats["images_rendered"] += 1
                except Exception:
                    pass

        style_name = (p.style.name or "").lower() if p.style else ""
        base_fs = 10.5
        base_bold = False
        space_after = 6.0
        if "heading 1" in style_name or style_name == "title":
            base_fs, base_bold, space_after = 16.5, True, 9.0
        elif "heading 2" in style_name:
            base_fs, base_bold, space_after = 13.5, True, 7.5
        elif "heading 3" in style_name or "heading" in style_name:
            base_fs, base_bold, space_after = 11.5, True, 6.5

        is_list = bool(p._p.xpath("./w:pPr/w:numPr")) or "list" in style_name
        indent = 16.0 if is_list else 0.0
        avail_w = max(80.0, content_w - indent)

        # Collect styled text segments
        segments: list[tuple[str, str, float, tuple[float, float, float], float]] = []
        for run in p.runs:
            txt = run.text or ""
            if not txt:
                continue
            r_bold = bool(run.bold) if run.bold is not None else base_bold
            r_italic = bool(run.italic)
            r_fs = float(run.font.size.pt) if run.font.size else base_fs
            dy = 0.0
            if run.font.subscript:
                r_fs = max(7.0, r_fs * 0.78)
                dy = 2.2
            elif run.font.superscript:
                r_fs = max(7.0, r_fs * 0.78)
                dy = -3.0
            rgb = (0.12, 0.14, 0.18)
            if run.font.color and run.font.color.rgb:
                rgb = _safe_rgb_from_hex(str(run.font.color.rgb), rgb)
            segments.append((txt, _fitz_font(r_bold, r_italic), r_fs, rgb, dy))

        full_text = "".join(seg[0] for seg in segments).strip()
        if not full_text:
            y += 4.0
            return

        if is_list and not full_text.startswith(("•", "-", "*")):
            segments.insert(0, ("• ", _fitz_font(True, False), base_fs, (0.15, 0.25, 0.45), 0.0))

        # Word-wrap segments into visual lines preserving run styling
        lines: list[list[tuple[str, str, float, tuple[float, float, float], float]]] = [[]]
        cur_w = 0.0
        for txt, fontname, fs, rgb, dy in segments:
            for part_idx, raw_part in enumerate(txt.split("\n")):
                if part_idx > 0:
                    lines.append([])
                    cur_w = 0.0
                tokens = re.findall(r"\S+\s*|\s+", raw_part)
                for tok in tokens:
                    tw = fitz.get_text_length(tok, fontname=fontname, fontsize=fs)
                    if cur_w + tw > avail_w and lines[-1]:
                        lines.append([])
                        cur_w = 0.0
                        tok = tok.lstrip()
                        tw = fitz.get_text_length(tok, fontname=fontname, fontsize=fs)
                    lines[-1].append((tok, fontname, fs, rgb, dy))
                    cur_w += tw

        for line_runs in lines:
            max_fs = max((r[2] for r in line_runs), default=base_fs)
            line_h = max_fs * 1.38
            ensure_space(line_h)
            x_cursor = m + indent
            baseline_y = y + max_fs
            for tok, fontname, fs, rgb, dy in line_runs:
                if tok:
                    page.insert_text((x_cursor, baseline_y + dy), tok, fontsize=fs, fontname=fontname, color=rgb)
                    x_cursor += fitz.get_text_length(tok, fontname=fontname, fontsize=fs)
            y += line_h
        y += space_after

    def render_table(tbl: Table) -> None:
        nonlocal y
        if not tbl.rows:
            return
        num_cols = max(len(r.cells) for r in tbl.rows)
        if num_cols == 0:
            return

        # Compute proportional column widths from actual content lengths
        if ai_enhance:
            col_chars = [
                max(
                    6,
                    min(
                        40,
                        max(
                            (len(r.cells[c].text.strip()) if c < len(r.cells) else 0)
                            for r in tbl.rows[:30]
                        ),
                    ),
                )
                for c in range(num_cols)
            ]
            tot = max(1, sum(col_chars))
            col_widths = [(ch / tot) * content_w for ch in col_chars]
        else:
            col_widths = [content_w / num_cols] * num_cols

        pad_x, pad_y = 5.0, 4.0
        fs = 9.0
        line_h = fs * 1.32

        for r_idx, row in enumerate(tbl.rows):
            is_header = r_idx == 0
            cells_lines: list[list[str]] = []
            max_lines = 1
            for c_idx in range(num_cols):
                txt = row.cells[c_idx].text.strip() if c_idx < len(row.cells) else ""
                wrapped = _wrap_text_lines(txt, _fitz_font(is_header, False), fs, max(20.0, col_widths[c_idx] - 2 * pad_x))
                cells_lines.append(wrapped)
                max_lines = max(max_lines, len(wrapped))

            row_h = max_lines * line_h + 2 * pad_y
            ensure_space(row_h)

            x0 = m
            for c_idx, wrapped in enumerate(cells_lines):
                cw = col_widths[c_idx]
                rect = fitz.Rect(x0, y, x0 + cw, y + row_h)
                if ai_enhance:
                    fill = (0.05, 0.25, 0.45) if is_header else ((0.96, 0.97, 0.99) if r_idx % 2 == 1 else None)
                    txt_color = (1.0, 1.0, 1.0) if is_header else (0.12, 0.14, 0.18)
                else:
                    fill = (0.93, 0.95, 0.98) if is_header else None
                    txt_color = (0.12, 0.14, 0.18)
                page.draw_rect(rect, color=(0.76, 0.80, 0.86), fill=fill, width=0.6)
                ty = y + pad_y + fs
                fontname = _fitz_font(is_header, False)
                for ln in wrapped:
                    page.insert_text((x0 + pad_x, ty), ln, fontsize=fs, fontname=fontname, color=txt_color)
                    ty += line_h
                x0 += cw
            y += row_h
        y += 8.0
        stats["tables_rendered"] += 1

    for child in doc.element.body:
        tag = child.tag.split("}")[-1]
        if tag == "p":
            render_paragraph(Paragraph(child, doc))
        elif tag == "tbl":
            render_table(Table(child, doc))

    if ai_enhance and len(out) > 0:
        total_p = len(out)
        for idx_p, pg in enumerate(out, 1):
            label = f"Page {idx_p} of {total_p}"
            pg.insert_text((pw - m - len(label) * 4.2, ph - 16), label, fontsize=8, fontname="helv", color=(0.45, 0.50, 0.58))

    return PdfResult(out.tobytes(garbage=4, deflate=True), "converted.pdf", metadata=stats)


# ---------------------------------------------------------------------------
# 2. Excel (XLSX) -> PDF
# ---------------------------------------------------------------------------

def xlsx_to_pdf_advanced(
    data: bytes,
    page_size: str = "a4",
    orientation: str = "portrait",
    margin: float = 32.0,
    sheet_names: list[str] | None = None,
    fit_columns: bool = False,
    fit_page: bool = False,
    ai_enhance: bool = True,
) -> PdfResult:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise PdfOperationError("Excel conversion requires openpyxl") from exc

    wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    pw, ph = _paper_dims(page_size, orientation)
    m = max(18.0, min(float(margin), 72.0))
    content_w = pw - 2 * m
    content_h = ph - 2 * m

    out = fitz.open()
    sheets_rendered = 0
    rows_rendered = 0

    for ws in wb.worksheets:
        if sheet_names and ws.title not in sheet_names:
            continue
        raw_rows = [list(r) for r in ws.iter_rows(values_only=True)]
        # Trim trailing completely empty rows
        while raw_rows and all(c is None or str(c).strip() == "" for c in raw_rows[-1]):
            raw_rows.pop()
        if not raw_rows:
            continue

        max_cols = max(len(r) for r in raw_rows)
        # Trim trailing completely empty columns
        while max_cols > 1 and all(
            (c >= len(r) or r[c] is None or str(r[c]).strip() == "")
            for r in raw_rows
            for c in [max_cols - 1]
        ):
            max_cols -= 1

        norm_rows = [
            ["" if (c >= len(r) or r[c] is None) else str(r[c]) for c in range(max_cols)]
            for r in raw_rows
        ]

        # Estimate proportional column widths from content lengths
        col_chars = [max((len(r[c]) for r in norm_rows[:60]), default=6) for c in range(max_cols)]
        col_chars = [max(6, min(ch, 34)) for ch in col_chars]
        total_chars = max(1, sum(col_chars))

        base_fs = 8.5
        if fit_columns or fit_page:
            # Shrink font cleanly when fitting many columns onto one page
            if max_cols >= 12:
                base_fs = 6.5
            elif max_cols >= 8:
                base_fs = 7.5

        col_widths = [(ch / total_chars) * content_w for ch in col_chars]
        if fit_page:
            # Scale font down if needed so all rows fit on one page
            est_row_h = base_fs * 1.45 + 6.0
            max_fit_fs = max(5.0, ((content_h - 26.0) / max(1, len(norm_rows)) - 6.0) / 1.45)
            base_fs = min(base_fs, max_fit_fs)

        line_h = base_fs * 1.32
        pad_x, pad_y = 4.0, 3.0

        def start_sheet_page(continued: bool = False) -> tuple[fitz.Page, float]:
            pg = out.new_page(width=pw, height=ph)
            title = f"{ws.title}{' (cont.)' if continued else ''}"
            pg.insert_text((m, m + 12), title, fontsize=11.5, fontname="hebo", color=(0.05, 0.25, 0.45) if ai_enhance else (0.12, 0.16, 0.24))
            if ai_enhance:
                pg.draw_line((m, m + 16), (pw - m, m + 16), color=(0.02, 0.39, 0.76), width=1.2)
            return pg, m + 23.0

        def draw_sheet_row(pg: fitz.Page, y_pos: float, row_vals: list[str], r_idx: int, is_header: bool) -> float:
            fontname = _fitz_font(is_header, False)
            wrapped_cells = [
                _wrap_text_lines(val, fontname, base_fs, max(16.0, col_widths[c_idx] - 2 * pad_x))
                for c_idx, val in enumerate(row_vals)
            ]
            max_lines = max((len(w) for w in wrapped_cells), default=1)
            row_h = max_lines * line_h + 2 * pad_y
            x0 = m
            for c_idx, lines in enumerate(wrapped_cells):
                cw = col_widths[c_idx]
                rect = fitz.Rect(x0, y_pos, x0 + cw, y_pos + row_h)
                if ai_enhance:
                    fill = (0.05, 0.25, 0.45) if is_header else ((0.96, 0.97, 0.99) if r_idx % 2 == 1 else None)
                    tcol = (1.0, 1.0, 1.0) if is_header else (0.10, 0.12, 0.16)
                else:
                    fill = (0.91, 0.94, 0.98) if is_header else ((0.98, 0.98, 0.99) if r_idx % 2 == 1 else None)
                    tcol = (0.10, 0.12, 0.16)
                pg.draw_rect(rect, color=(0.76, 0.80, 0.86), fill=fill, width=0.5)
                ty = y_pos + pad_y + base_fs
                for ln in lines:
                    pg.insert_text((x0 + pad_x, ty), ln, fontsize=base_fs, fontname=fontname, color=tcol)
                    ty += line_h
                x0 += cw
            return row_h

        page, y = start_sheet_page(False)
        sheets_rendered += 1
        header_row_vals = norm_rows[0] if norm_rows else None

        for r_idx, row_vals in enumerate(norm_rows):
            is_header = r_idx == 0
            fontname = _fitz_font(is_header, False)
            wrapped_cells = [
                _wrap_text_lines(val, fontname, base_fs, max(16.0, col_widths[c_idx] - 2 * pad_x))
                for c_idx, val in enumerate(row_vals)
            ]
            row_h = max((len(w) for w in wrapped_cells), default=1) * line_h + 2 * pad_y

            if not fit_page and y + row_h > ph - m:
                page, y = start_sheet_page(True)
                if ai_enhance and header_row_vals and not is_header:
                    y += draw_sheet_row(page, y, header_row_vals, 0, True)

            y += draw_sheet_row(page, y, row_vals, r_idx, is_header)
            rows_rendered += 1

    if len(out) == 0:
        pg = out.new_page(width=pw, height=ph)
        pg.insert_text((m, m + 20), "Workbook contains no printable cells.", fontsize=11)
    elif ai_enhance:
        total_p = len(out)
        for idx_p, pg in enumerate(out, 1):
            lbl = f"Page {idx_p} of {total_p}"
            pg.insert_text((pw - m - len(lbl) * 4.2, ph - 14), lbl, fontsize=8, fontname="helv", color=(0.45, 0.50, 0.58))

    return PdfResult(
        out.tobytes(garbage=4, deflate=True),
        "converted.pdf",
        metadata={"sheets_rendered": sheets_rendered, "rows_rendered": rows_rendered, "pages": len(out), "ai_enhanced": ai_enhance},
    )


# ---------------------------------------------------------------------------
# 3. PowerPoint (PPTX) -> PDF
# ---------------------------------------------------------------------------

def pptx_to_pdf_advanced(
    data: bytes,
    slide_ranges: str | None = None,
    ai_enhance: bool = True,
) -> PdfResult:
    try:
        from pptx import Presentation
        from pptx.enum.shapes import MSO_SHAPE_TYPE
    except ImportError as exc:
        raise PdfOperationError("PowerPoint conversion requires python-pptx") from exc

    prs = Presentation(io.BytesIO(data))
    total_slides = len(prs.slides)
    selected = set(range(total_slides)) if not slide_ranges else set(parse_page_ranges(slide_ranges, total_slides))

    sw_pt = float(prs.slide_width) / 12700.0 if prs.slide_width else 960.0
    sh_pt = float(prs.slide_height) / 12700.0 if prs.slide_height else 540.0

    out = fitz.open()
    slides_rendered = 0
    images_rendered = 0

    def _pptx_rgb(color_obj: Any, default: tuple[float, float, float] | None = None) -> tuple[float, float, float] | None:
        try:
            if color_obj is not None and color_obj.type is not None and hasattr(color_obj, "rgb"):
                return _safe_rgb_from_hex(str(color_obj.rgb), default or (0.12, 0.14, 0.18))
        except Exception:
            pass
        return default

    for idx, slide in enumerate(prs.slides):
        if idx not in selected:
            continue
        page = out.new_page(width=sw_pt, height=sh_pt)
        slides_rendered += 1

        # Solid slide background if present
        try:
            bg_fill = slide.background.fill
            if bg_fill.type is not None:
                bg_rgb = _pptx_rgb(bg_fill.fore_color)
                if bg_rgb is not None:
                    page.draw_rect(fitz.Rect(0, 0, sw_pt, sh_pt), color=None, fill=bg_rgb)
        except Exception:
            pass

        for shape in slide.shapes:
            x0 = float(getattr(shape, "left", 0) or 0) / 12700.0
            y0 = float(getattr(shape, "top", 0) or 0) / 12700.0
            w = float(getattr(shape, "width", 0) or 0) / 12700.0
            h = float(getattr(shape, "height", 0) or 0) / 12700.0
            rect = fitz.Rect(x0, y0, x0 + max(w, 4.0), y0 + max(h, 4.0))

            # Picture shape
            if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                try:
                    page.insert_image(rect, stream=shape.image.blob)
                    images_rendered += 1
                except Exception:
                    pass
                continue

            # Table shape
            if getattr(shape, "has_table", False):
                tbl = shape.table
                nrows = len(tbl.rows)
                ncols = len(tbl.columns)
                if nrows and ncols:
                    cw = w / ncols
                    rh = h / nrows
                    for ri, row in enumerate(tbl.rows):
                        for ci, cell in enumerate(row.cells):
                            crect = fitz.Rect(x0 + ci * cw, y0 + ri * rh, x0 + (ci + 1) * cw, y0 + (ri + 1) * rh)
                            page.draw_rect(
                                crect,
                                color=(0.70, 0.74, 0.80),
                                fill=(0.92, 0.94, 0.98) if ri == 0 else None,
                                width=0.6,
                            )
                            fs = 9.5
                            wrapped = _wrap_text_lines(cell.text.strip(), _fitz_font(ri == 0, False), fs, max(16.0, cw - 8.0))
                            ty = crect.y0 + 12.0
                            for ln in wrapped:
                                if ty <= crect.y1 - 2.0:
                                    page.insert_text((crect.x0 + 4.0, ty), ln, fontsize=fs, fontname=_fitz_font(ri == 0, False))
                                ty += fs * 1.25
                continue

            # Shape fill / outline
            try:
                fill_rgb = _pptx_rgb(shape.fill.fore_color) if shape.fill.type is not None else None
                line_rgb = (
                    _pptx_rgb(shape.line.color)
                    if (shape.line and shape.line.fill.type is not None)
                    else None
                )
                if fill_rgb is not None or line_rgb is not None:
                    page.draw_rect(rect, color=line_rgb, fill=fill_rgb, width=1.0)
            except Exception:
                pass

            # Text frame
            if getattr(shape, "has_text_frame", False):
                ty = y0 + 6.0
                for p in shape.text_frame.paragraphs:
                    txt = p.text.strip()
                    if not txt:
                        ty += 6.0
                        continue
                    fs = 14.0
                    bold = False
                    italic = False
                    rgb = (0.12, 0.14, 0.18)
                    if p.runs:
                        r0 = p.runs[0]
                        if r0.font.size:
                            fs = max(7.0, min(float(r0.font.size.pt), 44.0))
                        bold = bool(r0.font.bold)
                        italic = bool(r0.font.italic)
                        rgb = _pptx_rgb(r0.font.color, rgb) or rgb
                    fontname = _fitz_font(bold, italic)
                    for ln in _wrap_text_lines(txt, fontname, fs, max(24.0, w - 10.0)):
                        if ty + fs <= y0 + h + 8.0:
                            page.insert_text((x0 + 5.0, ty + fs), ln, fontsize=fs, fontname=fontname, color=rgb)
                        ty += fs * 1.3
                    ty += 4.0

    if len(out) == 0:
        pg = out.new_page(width=sw_pt, height=sh_pt)
        pg.insert_text((48, 72), "No slides matched the selected range.", fontsize=12)
    elif ai_enhance:
        total_s = len(out)
        for s_idx, pg in enumerate(out, 1):
            pg.draw_rect(fitz.Rect(0, 0, sw_pt, 5.0), color=None, fill=(0.02, 0.39, 0.76))
            lbl = f"{s_idx} / {total_s}"
            pg.insert_text((sw_pt - 48, sh_pt - 14), lbl, fontsize=8.5, fontname="helv", color=(0.45, 0.50, 0.58))

    return PdfResult(
        out.tobytes(garbage=4, deflate=True),
        "converted.pdf",
        metadata={"slides_rendered": slides_rendered, "images_rendered": images_rendered, "ai_enhanced": ai_enhance},
    )


# ---------------------------------------------------------------------------
# 4. PDF -> Excel (XLSX) Advanced
# ---------------------------------------------------------------------------

from .validation import sanitize_sheet_title, sanitize_xml_text


def _coerce_excel_value(val: str) -> Any:
    s = sanitize_xml_text(val).strip()
    if not s:
        return ""
    if re.fullmatch(r"-?\d+", s):
        try:
            return int(s)
        except ValueError:
            return s
    cleaned = s.replace(",", "")
    if re.fullmatch(r"-?\d+\.\d+", cleaned):
        try:
            return float(cleaned)
        except ValueError:
            return s
    return s


def _cluster_words_into_table(page: fitz.Page) -> list[list[str]]:
    """Fallback table extractor clustering words into aligned x-columns across lines."""
    words = page.get_text("words")
    if not words:
        return []
    # Group into lines by baseline y0 proximity
    lines: list[list[tuple[float, float, str]]] = []
    for x0, y0, x1, _y1, text, *_ in sorted(words, key=lambda w: (round(w[1] / 4), w[0])):
        if not lines or abs(y0 - lines[-1][0][1]) > 5.0:
            lines.append([(x0, y0, text)])
        else:
            lines[-1].append((x0, y0, text))

    # Merge tightly spaced words into cell phrases (gap > 14pt starts new cell)
    row_cells: list[list[tuple[float, str]]] = []
    col_anchors: list[float] = []
    for line in lines:
        line_sorted = sorted(line, key=lambda item: item[0])
        cells: list[tuple[float, str]] = []
        cur_x = line_sorted[0][0]
        cur_txt = line_sorted[0][2]
        prev_end = cur_x + len(cur_txt) * 4.2
        for x0, _y0, text in line_sorted[1:]:
            if x0 - prev_end > 16.0:
                cells.append((cur_x, cur_txt))
                cur_x = x0
                cur_txt = text
            else:
                cur_txt = f"{cur_txt} {text}"
            prev_end = x0 + len(text) * 4.2
        cells.append((cur_x, cur_txt))
        row_cells.append(cells)
        for cx, _ in cells:
            if not any(abs(cx - a) < 28.0 for a in col_anchors):
                col_anchors.append(cx)

    col_anchors.sort()
    grid: list[list[str]] = []
    for cells in row_cells:
        row = [""] * max(1, len(col_anchors))
        for cx, txt in cells:
            best_col = min(range(len(col_anchors)), key=lambda i: abs(col_anchors[i] - cx)) if col_anchors else 0
            row[best_col] = f"{row[best_col]} {txt}".strip() if row[best_col] else txt
        grid.append(row)
    return grid


def pdf_to_xlsx_advanced(
    data: bytes,
    page_ranges: str | None = None,
    merge_sheets: bool = False,
    use_ocr: bool = False,
    ai_enhance: bool = True,
) -> PdfResult:
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
        from openpyxl.utils import get_column_letter
    except ImportError as exc:
        raise PdfOperationError("PDF to Excel requires openpyxl") from exc

    doc = _open(data)
    wb = Workbook()
    wb.remove(wb.active)

    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="0D4073", end_color="0D4073", fill_type="solid")
    zebra_fill = PatternFill(start_color="F4F7FB", end_color="F4F7FB", fill_type="solid")
    thin_side = Side(style="thin", color="CBD5E1")
    cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    tables_detected = 0
    cv_tables_detected = 0
    plumber_tables_detected = 0
    rows_extracted = 0
    ai_provider = ""
    used_titles: set[str] = set()
    plumber_doc = None
    try:
        try:
            import pdfplumber

            plumber_doc = pdfplumber.open(io.BytesIO(data))
        except Exception:
            plumber_doc = None

        pages = list(range(len(doc))) if not page_ranges else parse_page_ranges(page_ranges, len(doc))
        combined_sheet = wb.create_sheet("Combined Data") if merge_sheets else None
        combined_row_cursor = 1

        for page_index in pages:
            page = doc[page_index]
            extracted_rows: list[list[str]] = []
            for strategy in ("lines", "text"):
                try:
                    found = page.find_tables(vertical_strategy=strategy, horizontal_strategy=strategy) if strategy == "text" else page.find_tables()
                    tbls = getattr(found, "tables", [])
                    if tbls:
                        tables_detected += len(tbls)
                        for tbl in tbls:
                            for row in tbl.extract() or []:
                                extracted_rows.append([str(cell or "").strip() for cell in row])
                        break
                except Exception:
                    continue

            if not extracted_rows and plumber_doc is not None and page_index < len(plumber_doc.pages):
                try:
                    p_page = plumber_doc.pages[page_index]
                    p_tables = p_page.extract_tables() or []
                    if not p_tables:
                        p_tables = p_page.extract_tables(
                            table_settings={"vertical_strategy": "text", "horizontal_strategy": "text"}
                        ) or []
                    if p_tables:
                        plumber_tables_detected += len(p_tables)
                        tables_detected += len(p_tables)
                        for tbl in p_tables:
                            for row in tbl or []:
                                clean_row = [str(cell or "").replace("\n", " ").strip() for cell in row]
                                if any(clean_row):
                                    extracted_rows.append(clean_row)
                except Exception:
                    pass

            if not extracted_rows:
                extracted_rows = _cluster_words_into_table(page)

            if use_ocr and not extracted_rows:
                from .ai.services.ocr_service import extract_text_with_ocr
                from .ai_conversion_enhancer import extract_cv_table_text, preprocess_image_for_ocr

                pix = page.get_pixmap(dpi=210, alpha=False)
                cleaned_png, _ = preprocess_image_for_ocr(pix.tobytes("png"))
                cv_rows = extract_cv_table_text(cleaned_png)
                if cv_rows:
                    extracted_rows = cv_rows
                    cv_tables_detected += 1
                else:
                    ocr_text, _ = extract_text_with_ocr(cleaned_png)
                    for ln in ocr_text.splitlines():
                        if ln.strip():
                            cols = [c.strip() for c in re.split(r"\t+|\s{2,}|\|", ln.strip()) if c.strip()]
                            if cols:
                                extracted_rows.append(cols)

            sheet_title = sanitize_sheet_title(f"Page {page_index + 1}")
            if ai_enhance and extracted_rows:
                from .ai_conversion_enhancer import ai_structure_table_and_sheet_name

                suggested_title, extracted_rows, ai_provider = ai_structure_table_and_sheet_name(
                    extracted_rows, page_index + 1
                )
                if not merge_sheets:
                    base_title = sanitize_sheet_title(suggested_title, fallback=f"Page {page_index + 1}")
                    candidate = base_title
                    suffix = 2
                    while candidate in used_titles:
                        candidate = sanitize_sheet_title(f"{base_title[:24]}_{suffix}", fallback=f"Page_{suffix}")
                        suffix += 1
                    sheet_title = candidate
                    used_titles.add(sheet_title)

            if merge_sheets and combined_sheet is not None:
                sheet = combined_sheet
                start_row = combined_row_cursor
            else:
                sheet = wb.create_sheet(sheet_title)
                start_row = 1

            for r_offset, row_vals in enumerate(extracted_rows):
                r_num = start_row + r_offset
                for c_idx, raw_val in enumerate(row_vals, 1):
                    cell = sheet.cell(r_num, c_idx, _coerce_excel_value(raw_val))
                    cell.alignment = Alignment(wrap_text=True, vertical="top")
                    cell.border = cell_border
                    if r_offset == 0 and not merge_sheets:
                        cell.font = header_font
                        cell.fill = header_fill
                    elif r_offset % 2 == 1:
                        cell.fill = zebra_fill
                rows_extracted += 1

            if merge_sheets and combined_sheet is not None:
                combined_row_cursor += len(extracted_rows) + 1
            else:
                sheet.freeze_panes = "A2"
                if extracted_rows and max(len(r) for r in extracted_rows) >= 1:
                    last_col = get_column_letter(max(len(r) for r in extracted_rows))
                    sheet.auto_filter.ref = f"A1:{last_col}{len(extracted_rows)}"

        # Auto-fit column widths across all sheets
        for ws in wb.worksheets:
            for col_cells in ws.columns:
                max_len = 0
                col_idx = col_cells[0].column
                for cell in col_cells:
                    val_str = str(cell.value or "")
                    max_len = max(max_len, min(48, max((len(ln) for ln in val_str.splitlines()), default=0)))
                ws.column_dimensions[get_column_letter(col_idx)].width = max(12, max_len + 4)

        stream = io.BytesIO()
        wb.save(stream)
        return PdfResult(
            stream.getvalue(),
            "converted.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            metadata={
                "sheets_created": len(wb.worksheets),
                "tables_detected": tables_detected,
                "cv_tables_detected": cv_tables_detected,
                "plumber_tables_detected": plumber_tables_detected,
                "rows_extracted": rows_extracted,
                "ai_enhanced": ai_enhance,
                **({"ai_provider": ai_provider} if ai_provider else {}),
            },
        )
    finally:
        if plumber_doc is not None:
            try:
                plumber_doc.close()
            except Exception:
                pass
        doc.close()


def render_xlsx_preview(xlsx_bytes: bytes, max_rows: int = 40) -> dict[str, Any]:
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(xlsx_bytes), data_only=True, read_only=True)
    try:
        sheets = []
        for ws in wb.worksheets[:10]:
            rows = []
            for idx, r in enumerate(ws.iter_rows(values_only=True)):
                if idx >= max_rows:
                    break
                vals = ["" if c is None else str(c)[:80] for c in r[:16]]
                if any(v.strip() for v in vals):
                    rows.append(vals)
            sheets.append({"title": ws.title, "rows": rows})
        return {"sheet_count": len(wb.worksheets), "sheets": sheets}
    finally:
        wb.close()


# ---------------------------------------------------------------------------
# 5. PDF -> PowerPoint (PPTX) Advanced (Hybrid Editable + Visual)
# ---------------------------------------------------------------------------

def pdf_to_pptx_advanced(
    data: bytes,
    mode: str = "hybrid",
    page_ranges: str | None = None,
    use_ocr: bool = False,
    ai_enhance: bool = True,
) -> PdfResult:
    try:
        from pptx import Presentation
        from pptx.dml.color import RGBColor
        from pptx.enum.shapes import MSO_SHAPE
        from pptx.util import Inches, Pt
    except ImportError as exc:
        raise PdfOperationError("PDF to PowerPoint requires python-pptx") from exc

    doc = _open(data)
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    pages = list(range(len(doc))) if not page_ranges else parse_page_ranges(page_ranges, len(doc))
    editable_boxes = 0
    tables_extracted = 0
    figures_preserved = 0
    ai_provider = ""

    try:
        for page_index in pages:
            page = doc[page_index]
            slide = prs.slides.add_slide(blank)

            if mode == "visual":
                pix = page.get_pixmap(matrix=fitz.Matrix(2.2, 2.2), alpha=False).tobytes("png")
                slide.shapes.add_picture(io.BytesIO(pix), 0, 0, width=prs.slide_width, height=prs.slide_height)
                figures_preserved += 1
                continue

            if ai_enhance:
                # Subtle top executive accent bars (#0463C2 + #FF9800)
                bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, prs.slide_width, Inches(0.08))
                bar.fill.solid()
                bar.fill.fore_color.rgb = RGBColor(4, 99, 194)
                bar.line.fill.background()

            # Scale factor from PDF page coordinates into 13.333 x 7.5 in slide
            pw = max(1.0, page.rect.width)
            ph = max(1.0, page.rect.height)
            sx = float(prs.slide_width) / pw
            sy = float(prs.slide_height) / ph

            # 1. Bake complex vector diagrams + labels as crisp figures
            diagram_regions = _detect_diagram_regions(page)
            excluded_rects: list[fitz.Rect] = []
            for fig_rect, _ in diagram_regions:
                pix = page.get_pixmap(clip=fig_rect, matrix=fitz.Matrix(2.5, 2.5), alpha=False).tobytes("png")
                slide.shapes.add_picture(
                    io.BytesIO(pix),
                    int(fig_rect.x0 * sx),
                    int(fig_rect.y0 * sy),
                    width=max(Inches(0.3), int(fig_rect.width * sx)),
                    height=max(Inches(0.3), int(fig_rect.height * sy)),
                )
                excluded_rects.append(fig_rect)
                figures_preserved += 1

            # 2. Extract tables as native editable PowerPoint tables
            try:
                found = page.find_tables()
                for tbl in getattr(found, "tables", []):
                    t_rows = tbl.extract() or []
                    if not t_rows:
                        continue
                    t_bbox = fitz.Rect(tbl.bbox)
                    excluded_rects.append(t_bbox)
                    nrows = len(t_rows)
                    ncols = max(len(r) for r in t_rows)
                    if nrows and ncols:
                        shape = slide.shapes.add_table(
                            nrows,
                            ncols,
                            int(t_bbox.x0 * sx),
                            int(t_bbox.y0 * sy),
                            max(Inches(1.0), int(t_bbox.width * sx)),
                            max(Inches(0.5), int(t_bbox.height * sy)),
                        )
                        for ri, row in enumerate(t_rows):
                            for ci in range(ncols):
                                val = sanitize_xml_text(row[ci] or "").strip() if ci < len(row) else ""
                                cell = shape.table.cell(ri, ci)
                                cell.text = val
                                for p in cell.text_frame.paragraphs:
                                    for r in p.runs:
                                        r.font.size = Pt(9)
                        tables_extracted += 1
            except Exception:
                pass

            # 3. Extract editable text blocks outside diagram/table regions
            raw = page.get_text("dict")
            page_text_blocks: list[str] = []
            for block in raw.get("blocks", []):
                if block.get("type") != 0:
                    continue
                brect = fitz.Rect(block["bbox"])
                if any(ex.intersects(brect) and (ex & brect).get_area() > brect.get_area() * 0.4 for ex in excluded_rects):
                    continue
                lines_text = []
                max_fs = 10.5
                is_bold = False
                for ln in block.get("lines", []):
                    spans = ln.get("spans", [])
                    ln_str = "".join(sp.get("text", "") for sp in spans).strip()
                    if ln_str:
                        lines_text.append(ln_str)
                    for sp in spans:
                        max_fs = max(max_fs, float(sp.get("size", 10.5)))
                        if "bold" in str(sp.get("font", "")).lower():
                            is_bold = True
                full_txt = "\n".join(lines_text).strip()
                if not full_txt:
                    continue
                page_text_blocks.append(full_txt)
                tb = slide.shapes.add_textbox(
                    int(brect.x0 * sx),
                    int(brect.y0 * sy),
                    max(Inches(0.8), int(brect.width * sx) + int(Inches(0.15))),
                    max(Inches(0.25), int(brect.height * sy) + int(Inches(0.08))),
                )
                tf = tb.text_frame
                tf.word_wrap = True
                tf.text = sanitize_xml_text(full_txt)
                scaled_pt = max(8.0, min(max_fs * (7.5 * 72.0 / ph), 34.0))
                for p in tf.paragraphs:
                    for r in p.runs:
                        r.font.size = Pt(scaled_pt)
                        r.font.bold = is_bold
                        r.font.color.rgb = RGBColor(13, 64, 115) if is_bold else RGBColor(30, 41, 59)
                editable_boxes += 1

            # OCR fallback for scanned pages in hybrid mode (with OpenCV deskew + AI slide structuring)
            if use_ocr and len(page.get_text("text").strip()) < 25:
                from .ai.services.ocr_service import extract_text_with_ocr
                from .ai_conversion_enhancer import ai_structure_slide_summary, preprocess_image_for_ocr

                pix = page.get_pixmap(dpi=210, alpha=False)
                cleaned_png, _ = preprocess_image_for_ocr(pix.tobytes("png"))
                ocr_txt, _ = extract_text_with_ocr(cleaned_png)
                if ocr_txt.strip():
                    lines = [ln.strip() for ln in ocr_txt.splitlines() if ln.strip()]
                    if ai_enhance:
                        s_title, s_bullets, ai_provider = ai_structure_slide_summary(lines, page_index + 1)
                        tb = slide.shapes.add_textbox(Inches(0.6), Inches(0.4), Inches(12.1), Inches(6.5))
                        tf = tb.text_frame
                        tf.word_wrap = True
                        p_title = tf.paragraphs[0]
                        p_title.text = sanitize_xml_text(s_title)
                        for r in p_title.runs:
                            r.font.size = Pt(22)
                            r.font.bold = True
                            r.font.color.rgb = RGBColor(13, 64, 115)
                        for b in s_bullets:
                            bp = tf.add_paragraph()
                            clean_b = sanitize_xml_text(b)
                            bp.text = f"• {clean_b}" if not clean_b.startswith("•") else clean_b
                            for r in bp.runs:
                                r.font.size = Pt(14)
                                r.font.color.rgb = RGBColor(30, 41, 59)
                    else:
                        tb = slide.shapes.add_textbox(Inches(0.6), Inches(0.6), Inches(12.1), Inches(6.2))
                        tf = tb.text_frame
                        tf.word_wrap = True
                        tf.text = sanitize_xml_text(ocr_txt).strip()
                        for p in tf.paragraphs:
                            for r in p.runs:
                                r.font.size = Pt(14)
                    editable_boxes += 1

        stream = io.BytesIO()
        prs.save(stream)
        return PdfResult(
            stream.getvalue(),
            "converted.pptx",
            "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            metadata={
                "mode": mode,
                "slides_created": len(prs.slides),
                "editable_text_boxes": editable_boxes,
                "tables_extracted": tables_extracted,
                "figures_preserved": figures_preserved,
                "ai_enhanced": ai_enhance,
                **({"ai_provider": ai_provider} if ai_provider else {}),
            },
        )
    finally:
        doc.close()


def render_pptx_preview(pptx_bytes: bytes, max_slides: int = 20) -> dict[str, Any]:
    from pptx import Presentation

    prs = Presentation(io.BytesIO(pptx_bytes))
    slides = []
    for idx, slide in enumerate(prs.slides, 1):
        if idx > max_slides:
            break
        texts: list[str] = []
        image_data_uri: str | None = None
        table_count = 0
        for sh in slide.shapes:
            if getattr(sh, "has_text_frame", False):
                t = sh.text_frame.text.strip()
                if t:
                    texts.append(html.unescape(t)[:300])
            if getattr(sh, "has_table", False):
                table_count += 1
            if image_data_uri is None and hasattr(sh, "image"):
                try:
                    b64 = base64.b64encode(sh.image.blob).decode("ascii")
                    ext = sh.image.ext or "png"
                    image_data_uri = f"data:image/{ext};base64,{b64}"
                except Exception:
                    pass
        slides.append(
            {
                "slide": idx,
                "texts": texts,
                "table_count": table_count,
                "image": image_data_uri,
            }
        )
    return {"slide_count": len(prs.slides), "slides": slides}


# ---------------------------------------------------------------------------
# 6. HTML / URL -> PDF (iLovePDF HTML to PDF parity)
# ---------------------------------------------------------------------------

def _validate_public_http_url(url: str) -> str:
    import ipaddress
    import socket
    from .orchestrator import validate_public_url

    try:
        return validate_public_url(url)
    except ValueError as exc:
        raise PdfOperationError(str(exc)) from exc


def _render_html_with_playwright(
    raw_html: str,
    page_size: str,
    orientation: str,
    margin: float,
) -> bytes | None:
    """Render HTML via headless Chromium in an isolated context with SSRF network blocking."""
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        return None

    from .orchestrator import validate_public_url

    pw_format = {
        "a4": "A4",
        "letter": "Letter",
        "legal": "Legal",
        "a3": "A3",
    }.get((page_size or "a4").lower(), "A4")
    margin_pt = f"{max(12.0, min(float(margin), 72.0)):.1f}pt"

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
        )
        try:
            context = browser.new_context(java_script_enabled=False, accept_downloads=False)

            def _route_guard(route):
                req_url = route.request.url
                if req_url.startswith(("data:", "about:blank")):
                    route.continue_()
                    return
                try:
                    validate_public_url(req_url)
                    route.continue_()
                except ValueError:
                    route.abort()

            context.route("**/*", _route_guard)
            page = context.new_page()
            page.set_content(raw_html, wait_until="load", timeout=15000)
            pdf_bytes = page.pdf(
                format=pw_format,
                landscape=(orientation or "portrait").lower() == "landscape",
                print_background=True,
                margin={
                    "top": margin_pt,
                    "right": margin_pt,
                    "bottom": margin_pt,
                    "left": margin_pt,
                },
            )
            return pdf_bytes
        finally:
            browser.close()


def html_to_pdf_advanced(
    *,
    html_bytes: bytes | None = None,
    html_content: str = "",
    html_url: str = "",
    page_size: str = "a4",
    orientation: str = "portrait",
    margin: float = 36.0,
    ai_enhance: bool = True,
) -> PdfResult:
    """Convert raw HTML, an uploaded .html/.htm file, or a public webpage URL to PDF."""
    raw_html = html_content.strip()
    source_label = "html"

    if not raw_html and html_bytes:
        raw_html = html_bytes.decode("utf-8", errors="replace").strip()
        source_label = "html-file"
    elif not raw_html and html_url.strip():
        from .orchestrator import fetch_public_url_safely

        try:
            raw_html = fetch_public_url_safely(html_url, timeout=15.0)
            source_label = "url"
        except Exception as exc:
            raise PdfOperationError(f"Could not fetch URL for PDF conversion: {exc}") from exc

    if not raw_html:
        raise PdfOperationError("Provide an HTML file, HTML markup, or a public URL")

    if ai_enhance:
        # Strip non-printable scripts/noscript blocks cleanly before rendering
        raw_html = re.sub(r"<script\b[^>]*>[\s\S]*?</script>", "", raw_html, flags=re.IGNORECASE)
        raw_html = re.sub(r"<noscript\b[^>]*>[\s\S]*?</noscript>", "", raw_html, flags=re.IGNORECASE)

    # Ensure sensible baseline CSS styling when converting plain HTML fragments
    default_css = (
        "body { font-family: sans-serif; font-size: 10.5pt; color: #1e293b; line-height: 1.45; } "
        "h1, h2, h3 { color: #0d4073; margin-top: 10pt; margin-bottom: 6pt; } "
        "table { border-collapse: collapse; width: 100%; margin: 8pt 0; } "
        "th, td { border: 1px solid #cbd5e1; padding: 5pt 7pt; text-align: left; } "
        "th { background-color: #0d4073; color: #ffffff; font-weight: bold; } "
        "tr:nth-child(even) td { background-color: #f4f7fb; } "
        "pre, code { background: #f8fafc; padding: 2pt 4pt; font-family: monospace; }"
    )
    if "<html" not in raw_html.lower():
        raw_html = f"<!DOCTYPE html><html><head><style>{default_css}</style></head><body>{raw_html}</body></html>"
    elif "<style" not in raw_html.lower():
        raw_html = raw_html.replace("</head>", f"<style>{default_css}</style></head>") if "</head>" in raw_html.lower() else raw_html

    engine = "fitz-story"
    try:
        pw_pdf = _render_html_with_playwright(raw_html, page_size, orientation, margin)
    except Exception:
        pw_pdf = None

    if pw_pdf:
        with fitz.open(stream=pw_pdf, filetype="pdf") as rendered:
            pages_written = len(rendered)
        return PdfResult(
            pw_pdf,
            "converted.pdf",
            metadata={"source": source_label, "pages": pages_written, "engine": "playwright-chromium"},
        )

    pw, ph = _paper_dims(page_size, orientation)
    m = max(16.0, min(float(margin), 72.0))
    media_rect = fitz.Rect(0, 0, pw, ph)
    content_rect = fitz.Rect(m, m, pw - m, ph - m)

    buf = io.BytesIO()
    story = fitz.Story(html=raw_html)
    writer = fitz.DocumentWriter(buf)
    pages_written = 0
    try:
        more = True
        while more and pages_written < 200:
            dev = writer.begin_page(media_rect)
            more, _ = story.place(content_rect)
            story.draw(dev, fitz.Matrix(1, 1))
            writer.end_page()
            pages_written += 1
    finally:
        writer.close()

    return PdfResult(
        buf.getvalue(),
        "converted.pdf",
        metadata={"source": source_label, "pages": pages_written, "engine": engine},
    )


# ---------------------------------------------------------------------------
# 7. PDF -> PDF/A Archival Conversion (iLovePDF PDF to PDF/A parity)
# ---------------------------------------------------------------------------

def _verify_pdfa_conformance(pdf_bytes: bytes, expected_part: str, expected_conf: str) -> dict[str, Any]:
    """Verify PDF/A conformance using veraPDF when installed, otherwise structural XMP + OutputIntent checks."""
    verapdf_bin = shutil.which("verapdf")
    if verapdf_bin:
        flavour = f"{expected_part}{expected_conf.lower()}"
        with tempfile.TemporaryDirectory(prefix="fms-verapdf-") as tmp:
            target = Path(tmp) / "candidate.pdf"
            target.write_bytes(pdf_bytes)
            proc = subprocess.run(
                [verapdf_bin, "--flavour", flavour, "--format", "json", str(target)],
                capture_output=True,
                text=True,
                timeout=60,
            )
            if proc.returncode in (0, 1) and proc.stdout:
                is_compliant = '"compliant":true' in proc.stdout.replace(" ", "").lower()
                return {"verifier": "verapdf", "verified": is_compliant}

    # Structural verification fallback: confirm XMP pdfaid part/conformance and Catalog OutputIntents
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    try:
        xml_meta = doc.get_xml_metadata() or ""
        cat_xref = doc.pdf_catalog()
        cat_obj = doc.xref_object(cat_xref) if cat_xref else ""
        has_part = f"pdfaid:part>{expected_part}<" in xml_meta or f'pdfaid:part="{expected_part}"' in xml_meta
        has_conf = f"pdfaid:conformance>{expected_conf}<" in xml_meta or f'pdfaid:conformance="{expected_conf}"' in xml_meta
        has_intent = "OutputIntents" in cat_obj
        return {
            "verifier": "structural-xmp",
            "verified": bool(len(doc) > 0 and has_part and has_conf and has_intent),
            "has_xmp_pdfaid": bool(has_part and has_conf),
            "has_output_intent": has_intent,
        }
    finally:
        doc.close()


def _convert_with_ghostscript_pdfa(pdf_bytes: bytes, part: str, conformance: str) -> bytes | None:
    """Convert PDF to PDF/A via Ghostscript (`gs`) when installed."""
    gs_bin = shutil.which("gs") or shutil.which("gswin64c")
    if not gs_bin:
        return None
    pdfa_flag = {"1": "1", "2": "2", "3": "3"}.get(part, "2")
    with tempfile.TemporaryDirectory(prefix="fms-gs-pdfa-") as tmp:
        tmp_dir = Path(tmp)
        in_path = tmp_dir / "input.pdf"
        out_path = tmp_dir / "output_pdfa.pdf"
        in_path.write_bytes(pdf_bytes)
        cmd = [
            gs_bin,
            f"-dPDFA={pdfa_flag}",
            "-dBATCH",
            "-dNOPAUSE",
            "-dNOOUTERSAVE",
            "-sProcessColorModel=DeviceRGB",
            "-sDEVICE=pdfwrite",
            "-dPDFACompatibilityPolicy=1",
            f"-sOutputFile={out_path}",
            str(in_path),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if proc.returncode == 0 and out_path.exists() and out_path.stat().st_size > 0:
            return out_path.read_bytes()
    return None


def pdf_to_pdfa_advanced(
    data: bytes,
    level: str = "2b",
    flatten_annotations: bool = True,
) -> PdfResult:
    """Prepare an archival PDF/A-compliant document via Ghostscript/PyMuPDF and verify conformance."""
    norm_level = (level or "2b").lower().strip()
    if norm_level not in {"1b", "2b", "3b"}:
        norm_level = "2b"
    part = norm_level[0]
    conformance = norm_level[1].upper()

    doc = _open(data)
    try:
        if doc.needs_pass:
            raise PdfOperationError("Unlock password-protected PDF before converting to PDF/A")

        annotations_flattened = 0
        if flatten_annotations:
            for page in doc:
                annots = list(page.annots() or [])
                if annots:
                    annotations_flattened += len(annots)
                    pix = page.get_pixmap(dpi=180, alpha=False)
                    rect = page.rect
                    for annot in annots:
                        page.delete_annot(annot)
                    if len(page.get_text("text").strip()) < 10:
                        page.insert_image(rect, stream=pix.tobytes("png"))

        # Inject standard PDF/A XMP metadata block
        title = html.escape((doc.metadata or {}).get("title") or "Archived Document")
        xmp_xml = (
            '<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>'
            '<x:xmpmeta xmlns:x="adobe:ns:meta/">'
            '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            '<rdf:Description rdf:about="" xmlns:pdfaid="http://www.aiim.org/pdfa/ns/id/">'
            f"<pdfaid:part>{part}</pdfaid:part>"
            f"<pdfaid:conformance>{conformance}</pdfaid:conformance>"
            "</rdf:Description>"
            '<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f"<dc:title><rdf:Alt><rdf:li xml:lang=\"x-default\">{title}</rdf:li></rdf:Alt></dc:title>"
            "</rdf:Description>"
            "</rdf:RDF></x:xmpmeta><?xpacket end=\"w\"?>"
        )
        doc.set_xml_metadata(xmp_xml)

        cat_xref = doc.pdf_catalog()
        if cat_xref and "OutputIntents" not in doc.xref_object(cat_xref):
            intent_xref = doc.get_new_xref()
            doc.update_object(
                intent_xref,
                "<< /Type /OutputIntent /S /GTS_PDFA1 /OutputConditionIdentifier (sRGB IEC61966-2.1) /RegistryName (http://www.color.org) >>",
            )
            doc.xref_set_key(cat_xref, "OutputIntents", f"[{intent_xref} 0 R]")

        try:
            doc.subset_fonts()
        except Exception:
            pass

        prepared_bytes = doc.tobytes(garbage=4, deflate=True, clean=True)
        page_count = len(doc)
    finally:
        doc.close()

    engine = "pymupdf"
    out_bytes = prepared_bytes
    try:
        gs_bytes = _convert_with_ghostscript_pdfa(prepared_bytes, part, conformance)
        if gs_bytes:
            out_bytes = gs_bytes
            engine = "ghostscript"
    except Exception:
        pass

    verification = _verify_pdfa_conformance(out_bytes, part, conformance)
    # Ensure structural XMP + OutputIntent remain intact even if Ghostscript rewrote metadata stream format
    if not verification.get("verified") and engine == "ghostscript":
        re_doc = _open(out_bytes)
        try:
            re_doc.set_xml_metadata(xmp_xml)
            cat_xref = re_doc.pdf_catalog()
            if cat_xref and "OutputIntents" not in re_doc.xref_object(cat_xref):
                intent_xref = re_doc.get_new_xref()
                re_doc.update_object(
                    intent_xref,
                    "<< /Type /OutputIntent /S /GTS_PDFA1 /OutputConditionIdentifier (sRGB IEC61966-2.1) /RegistryName (http://www.color.org) >>",
                )
                re_doc.xref_set_key(cat_xref, "OutputIntents", f"[{intent_xref} 0 R]")
            out_bytes = re_doc.tobytes(garbage=4, deflate=True, clean=True)
        finally:
            re_doc.close()
        verification = _verify_pdfa_conformance(out_bytes, part, conformance)

    return PdfResult(
        out_bytes,
        f"archived-pdfa-{norm_level}.pdf",
        metadata={
            "pdfa_level": f"PDF/A-{part}{conformance}",
            "pages": page_count,
            "annotations_flattened": annotations_flattened,
            "engine": engine,
            **verification,
        },
    )


def render_image_preview(data: bytes, filename: str = "image.png", media_type: str = "image/png") -> dict[str, Any]:
    """Return a structured base64 preview payload for image outputs."""
    import base64
    from PIL import Image

    mime = media_type if (media_type or "").startswith("image/") else "image/png"
    ext = Path(filename or "").suffix.lower()
    if ext in (".jpg", ".jpeg"):
        mime = "image/jpeg"
    elif ext == ".webp":
        mime = "image/webp"
    elif ext == ".png":
        mime = "image/png"
    width = 0
    height = 0
    try:
        with Image.open(io.BytesIO(data)) as im:
            width, height = im.size
    except Exception:
        pass
    b64 = base64.b64encode(data).decode("ascii")
    return {
        "type": "image",
        "filename": filename,
        "width": width,
        "height": height,
        "image": f"data:{mime};base64,{b64}",
    }


def render_zip_preview(data: bytes, max_items: int = 24) -> dict[str, Any]:
    """Inspect a ZIP archive and return file metadata plus thumbnails for embedded images."""
    import base64
    import zipfile

    img_exts = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
    entries: list[dict[str, Any]] = []
    images: list[dict[str, str]] = []
    total_count = 0
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        total_count = len(infos)
        for info in infos[:max_items]:
            ext = Path(info.filename).suffix.lower()
            entry: dict[str, Any] = {
                "name": info.filename,
                "size_bytes": info.file_size,
                "is_image": ext in img_exts,
            }
            entries.append(entry)
            if ext in img_exts and info.file_size <= 8 * 1024 * 1024 and len(images) < max_items:
                try:
                    raw_img = zf.read(info.filename)
                    mime = "image/jpeg" if ext in (".jpg", ".jpeg") else ("image/webp" if ext == ".webp" else "image/png")
                    b64 = base64.b64encode(raw_img).decode("ascii")
                    images.append({"name": info.filename, "data_uri": f"data:{mime};base64,{b64}"})
                except Exception:
                    continue
    return {
        "type": "zip",
        "total_items": total_count,
        "truncated": total_count > max_items,
        "entries": entries,
        "images": images,
    }


def render_text_preview(data: bytes, *, is_json: bool = False, max_chars: int = 60000) -> dict[str, Any]:
    """Return a UTF-8 text or pretty-formatted JSON preview payload."""
    import json

    raw_text = data.decode("utf-8", errors="replace")
    if is_json:
        try:
            parsed = json.loads(raw_text)
            raw_text = json.dumps(parsed, indent=2, ensure_ascii=False)
        except Exception:
            pass
    total_chars = len(raw_text)
    truncated = total_chars > max_chars
    return {
        "type": "json" if is_json else "text",
        "content": raw_text[:max_chars],
        "total_chars": total_chars,
        "truncated": truncated,
    }
