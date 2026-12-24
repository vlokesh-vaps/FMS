"""Advanced PDF-to-DOCX conversion engine.

Solves the key failure modes of raw PDF-to-Word conversion on complex textbooks,
reports, and illustrated documents:
1. Composite vector diagram & chart preservation (renders vector artwork together
   with internal labels and overlapping images at high DPI instead of dropping
   curves/arrows or scattering labels into broken paragraphs).
2. Wingdings / ZapfDingbats / Symbol / PUA bullet normalization (fixes 'z' bullets).
3. Geometric subscript & superscript detection and DOCX run restoration.
4. Table, callout-box, line-spacing, and blank-page XML repair (converts exact
   row heights to atLeast so text is never clipped, clamps overflowing tables,
   and strips redundant blank overflow pages).
5. Rich HTML/JSON DOCX preview extraction for in-browser inspection.
"""

from __future__ import annotations

import base64
import html
import io
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pymupdf as fitz
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from .pdf_ops import PdfOperationError, PdfResult, _open

# Bullet glyphs commonly produced when Wingdings / ZapfDingbats / Symbol fonts
# map to ASCII or Unicode Private Use Area codepoints.
_PUA_BULLET_CHARS = {
    "\uf0b7", "\uf0a7", "\uf0d8", "\uf0fc", "\uf076", "\uf0a8", "\uf06e",
    "\uf06c", "\uf075", "\uf071", "\uf072", "\uf073", "\uf077", "\uf07a",
    "\u2022", "\u25cf", "\u25aa", "\u25a0", "\u25c6", "\u25b8", "\u27a2",
}
_SYMBOL_FONT_HINTS = ("wingding", "webding", "dingbat", "symbol", "marlett", "mt extra")
_BULLET_CHAR_MAP = {
    "z": "•",
    "l": "•",
    "n": "▪",
    "u": "◆",
    "v": "❖",
    "q": "▪",
    "r": "▪",
    "s": "▲",
    "w": "◆",
    "x": "▸",
    "y": "▸",
    "¨": "▪",
    "": "➢",
    "": "•",
    "ü": "✓",
}

_CHEMICAL_SCRIPT_TOKENS: list[tuple[re.Pattern[str], list[tuple[str, str]]]] = []

# Matches common scientific/chemical formulas only when digits/charges are attached
# cleanly to known patterns, used as fallback when font-size metadata was flattened.
_CHEM_FORMULA_RE = re.compile(
    r"\b("
    r"(?:CO|SO|NO|PO|ClO|H|O|N|C)(?:2|3|4|6|12)"
    r"|C6H12O6|H2O|H2S|NH3|CH4|NO2|CO2|O2|N2|H2|NADPH2|FADH2|RuBP|PGA|OAA"
    r"|P680|P700|Q10|C3|C4"
    r")\b"
)


@dataclass
class ConversionStats:
    """Diagnostics gathered during advanced PDF -> DOCX conversion."""

    mode: str = "advanced"
    pages_converted: int = 0
    diagrams_preserved: int = 0
    bullets_fixed: int = 0
    tables_repaired: int = 0
    subscripts_restored: int = 0
    blank_pages_removed: int = 0
    cv_tables_detected: int = 0
    ai_enhanced: bool = False
    ai_provider: str = ""
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "pages_converted": self.pages_converted,
            "diagrams_preserved": self.diagrams_preserved,
            "bullets_fixed": self.bullets_fixed,
            "tables_repaired": self.tables_repaired,
            "subscripts_restored": self.subscripts_restored,
            "blank_pages_removed": self.blank_pages_removed,
            "cv_tables_detected": self.cv_tables_detected,
            "ai_enhanced": self.ai_enhanced,
            "ai_provider": self.ai_provider,
            "warnings": self.warnings,
        }


@dataclass
class _ScriptHint:
    """Tracks a subscript or superscript span detected from PDF geometry."""

    page_index: int
    text: str
    kind: str  # "sub" or "sup"
    parent_text: str


def _is_chrome_drawing(rect: fitz.Rect, page_rect: fitz.Rect) -> bool:
    """Return True if a drawing is likely a page header/footer/margin rule."""
    pw, ph = page_rect.width, page_rect.height
    if rect.is_empty or (rect.width <= 0.2 and rect.height <= 0.2):
        return True
    # Full-width horizontal divider or header/footer strip
    if rect.width > pw * 0.55 and rect.height < 28 and (rect.y0 < ph * 0.11 or rect.y1 > ph * 0.90):
        return True
    # Long vertical margin bar / column separator
    if rect.height > ph * 0.45 and rect.width < 18:
        return True
    # Outer page border frame
    if rect.width > pw * 0.85 and rect.height > ph * 0.85:
        return True
    return False


def _detect_chrome_divider_x(page: fitz.Page) -> tuple[float | None, float | None]:
    """Find left/right vertical margin rules (e.g. textbook sidebar dividers)."""
    pw, ph = page.rect.width, page.rect.height
    left_x: float | None = None
    right_x: float | None = None
    for d in page.get_drawings():
        r = fitz.Rect(d["rect"])
        if r.height > ph * 0.45 and r.width < 18:
            cx = (r.x0 + r.x1) * 0.5
            if cx < pw * 0.32:
                left_x = max(left_x, r.x1) if left_x is not None else r.x1
            elif cx > pw * 0.68:
                right_x = min(right_x, r.x0) if right_x is not None else r.x0
    return left_x, right_x


def _cluster_rects(rects: list[fitz.Rect], gap_x: float, gap_y: float) -> list[fitz.Rect]:
    """Merge bounding rectangles that overlap within `(gap_x, gap_y)`."""
    n = len(rects)
    if n == 0:
        return []
    parent = list(range(n))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for i in range(n):
        ri = fitz.Rect(rects[i].x0 - gap_x, rects[i].y0 - gap_y, rects[i].x1 + gap_x, rects[i].y1 + gap_y)
        for j in range(i + 1, n):
            if ri.intersects(rects[j]):
                union(i, j)

    groups: dict[int, fitz.Rect] = {}
    for i in range(n):
        root = find(i)
        if root in groups:
            groups[root] |= rects[i]
        else:
            groups[root] = fitz.Rect(rects[i])
    return list(groups.values())


def _has_non_iso_items(drawing: dict[str, Any]) -> bool:
    """Check whether a PyMuPDF drawing contains curves, quads, or diagonal segments."""
    for item in drawing.get("items", ()):
        op = item[0]
        if op in ("c", "qu"):
            return True
        if op == "l":
            p1, p2 = item[1], item[2]
            if abs(p1.x - p2.x) > 1.5 and abs(p1.y - p2.y) > 1.5:
                return True
    return False


def _collect_text_spans(page: fitz.Page) -> list[dict[str, Any]]:
    """Extract normalized text spans with bbox, baseline, size, and font."""
    spans: list[dict[str, Any]] = []
    raw = page.get_text("dict")
    for block in raw.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            line_spans = line.get("spans", [])
            for sp in line_spans:
                txt = sp.get("text", "")
                if not txt or not txt.strip():
                    continue
                spans.append(
                    {
                        "text": txt,
                        "bbox": fitz.Rect(sp["bbox"]),
                        "origin": sp.get("origin", (sp["bbox"][0], sp["bbox"][3])),
                        "size": float(sp.get("size", 10.0)),
                        "font": str(sp.get("font", "")),
                        "line_bbox": fitz.Rect(line["bbox"]),
                    }
                )
    return spans


def _detect_script_hints(page: fitz.Page, page_idx: int) -> list[_ScriptHint]:
    """Identify subscript/superscript spans from baseline and font-size offsets."""
    hints: list[_ScriptHint] = []
    raw = page.get_text("dict")
    for block in raw.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            line_spans = [s for s in line.get("spans", []) if s.get("text", "").strip()]
            if len(line_spans) < 2:
                continue
            sizes = [float(s.get("size", 10.0)) for s in line_spans]
            max_size = max(sizes)
            for idx, sp in enumerate(line_spans):
                sz = float(sp.get("size", 10.0))
                txt = sp.get("text", "").strip()
                if sz >= max_size * 0.86 or len(txt) > 6:
                    continue
                # Compare against nearest normal-sized neighbor on the same line
                neighbor = None
                for offset in (-1, 1):
                    ni = idx + offset
                    if 0 <= ni < len(line_spans) and float(line_spans[ni].get("size", 10.0)) >= max_size * 0.90:
                        neighbor = line_spans[ni]
                        break
                if not neighbor:
                    continue
                y_sp = float(sp.get("origin", (0, sp["bbox"][3]))[1])
                y_nb = float(neighbor.get("origin", (0, neighbor["bbox"][3]))[1])
                dy = y_sp - y_nb
                if dy > 1.0:
                    hints.append(_ScriptHint(page_idx, txt, "sub", neighbor.get("text", "").strip()))
                elif dy < -1.5:
                    hints.append(_ScriptHint(page_idx, txt, "sup", neighbor.get("text", "").strip()))
    return hints


def _is_prose_or_table_container(
    cluster_rect: fitz.Rect,
    cluster_drawings: list[dict[str, Any]],
    spans: list[dict[str, Any]],
    page_rect: fitz.Rect,
) -> bool:
    """Return True if a drawing cluster is a prose callout box or text table, not a diagram.

    We want to keep tables (e.g. Table 11.1) and shaded prose callout boxes editable
    in Word while baking actual vector illustrations, charts, graphs, badges, and flowcharts.
    """
    has_non_iso = any(_has_non_iso_items(d) for d in cluster_drawings)
    inner_spans = [s for s in spans if cluster_rect.intersects(s["bbox"])]

    # Small square/badge containing 1 short token (e.g. chapter badge "11") should stay intact
    if 20 <= cluster_rect.width <= 60 and 20 <= cluster_rect.height <= 60 and len(inner_spans) <= 2:
        total_chars = sum(len(s["text"].strip()) for s in inner_spans)
        if total_chars <= 4:
            return False

    # Small icon or medium graphic with curves/diagonals is a figure/icon, not a table.
    if has_non_iso and (cluster_rect.width < page_rect.width * 0.92):
        # Check if it's just a rounded border box around long prose paragraphs
        long_lines = sum(1 for s in inner_spans if len(s["text"].strip()) > 52)
        if long_lines >= 3 and len(cluster_drawings) <= 4:
            return True
        # Large container whose interior has long table-like cell sentences
        avg_len = sum(len(s["text"].strip()) for s in inner_spans) / max(1, len(inner_spans))
        if cluster_rect.width > page_rect.width * 0.55 and cluster_rect.height > 150 and avg_len > 36 and len(cluster_drawings) < 8:
            return True
        return False

    # Purely iso-oriented drawings: treat as table/callout unless it looks like a
    # dense multi-node flowchart / axis graph with short labels only.
    if not inner_spans:
        return len(cluster_drawings) < 3

    long_prose_spans = sum(1 for s in inner_spans if len(s["text"].strip()) > 45)
    if long_prose_spans >= 2:
        return True

    # If wide horizontal shaded header bar with 1-3 words (e.g. "11.5 BIOSYNTHETIC PATHWAY")
    if cluster_rect.height < 42 and cluster_rect.width > page_rect.width * 0.35 and len(cluster_drawings) <= 3:
        return True

    # Large grid with mostly full-sentence cells -> table
    if cluster_rect.width > page_rect.width * 0.55 and cluster_rect.height > 120 and len(inner_spans) > 6:
        avg_len = sum(len(s["text"].strip()) for s in inner_spans) / max(1, len(inner_spans))
        if avg_len > 22:
            return True

    return not has_non_iso and len(cluster_drawings) < 5


def _detect_diagram_regions(page: fitz.Page) -> list[tuple[fitz.Rect, list[fitz.Rect]]]:
    """Find composite diagram bounding boxes (vector, raster, or hybrid) and their labels.

    Returns a list of ``(diagram_rect, label_rects_to_erase)`` sorted top-to-bottom.
    """
    page_rect = page.rect
    pw, ph = page_rect.width, page_rect.height
    left_div_x, right_div_x = _detect_chrome_divider_x(page)
    spans = _collect_text_spans(page)

    # 1. Cluster raster images (also merges scanline-strip icons like 1px-tall slices)
    raw_img_rects: list[fitz.Rect] = []
    for img in page.get_images(full=True):
        try:
            for r in page.get_image_rects(img):
                if r.is_empty or (r.width < 2 and r.height < 2):
                    continue
                if r.width > pw * 0.88 and r.height > ph * 0.88:
                    continue
                raw_img_rects.append(r)
        except Exception:
            continue
    img_clusters = [r for r in _cluster_rects(raw_img_rects, gap_x=6.0, gap_y=4.0) if r.width >= 14 and r.height >= 14]

    # 2. Cluster non-chrome vector drawings
    drawings = [
        d for d in page.get_drawings()
        if not _is_chrome_drawing(fitz.Rect(d["rect"]), page_rect)
    ]
    vec_rects = [fitz.Rect(d["rect"]) for d in drawings]
    vec_groups: dict[int, list[int]] = {}
    if drawings:
        n = len(drawings)
        parent = list(range(n))

        def find(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        def union(a: int, b: int) -> None:
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra

        for i in range(n):
            ri = fitz.Rect(vec_rects[i].x0 - 18.0, vec_rects[i].y0 - 14.0, vec_rects[i].x1 + 18.0, vec_rects[i].y1 + 14.0)
            for j in range(i + 1, n):
                if ri.intersects(vec_rects[j]):
                    union(i, j)
        for i in range(n):
            vec_groups.setdefault(find(i), []).append(i)

    # Candidate core graphic regions from BOTH vectors and rasters
    candidate_cores: list[fitz.Rect] = []
    for idxs in vec_groups.values():
        cluster_drawings = [drawings[i] for i in idxs]
        union_rect = fitz.Rect(vec_rects[idxs[0]])
        for i in idxs[1:]:
            union_rect |= vec_rects[i]
        if union_rect.width < 16 or union_rect.height < 16:
            continue
        if _is_prose_or_table_container(union_rect, cluster_drawings, spans, page_rect):
            continue
        candidate_cores.append(union_rect)

    for ir in img_clusters:
        candidate_cores.append(ir)

    if not candidate_cores:
        return []

    # Merge overlapping or closely adjacent vector + raster cores into composite figure cores
    core_regions = _cluster_rects(candidate_cores, gap_x=14.0, gap_y=12.0)

    # Pre-compute full-width body prose lines so label absorption never swallows body text
    prose_y_bounds = [
        sp["bbox"] for sp in spans
        if len(sp["text"].strip()) > 46 and not re.match(r"^(?:Fig\.?|Figure)\s*\d+", sp["text"].strip(), re.IGNORECASE)
    ]

    diagram_regions: list[tuple[fitz.Rect, list[fitz.Rect]]] = []
    for core_rect in core_regions:
        is_substantial_figure = core_rect.width >= 75 and core_rect.height >= 60
        is_sidebar = (left_div_x is not None and core_rect.x1 <= left_div_x + 4) or (
            right_div_x is not None and core_rect.x0 >= right_div_x - 4
        )

        # Determine safe label-absorption zone around core_rect
        if is_substantial_figure and not is_sidebar:
            pad_x, pad_y_top, pad_y_bot = 75.0, 30.0, 36.0
        elif is_sidebar:
            pad_x, pad_y_top, pad_y_bot = 36.0, 8.0, 22.0
        else:
            pad_x, pad_y_top, pad_y_bot = 14.0, 10.0, 10.0

        zone_x0 = max(0.0, core_rect.x0 - pad_x)
        zone_x1 = min(pw, core_rect.x1 + pad_x)
        if is_sidebar:
            if left_div_x is not None and core_rect.x1 <= left_div_x + 4:
                zone_x1 = min(zone_x1, left_div_x - 1.5)
            if right_div_x is not None and core_rect.x0 >= right_div_x - 4:
                zone_x0 = max(zone_x0, right_div_x + 1.5)
        else:
            if left_div_x is not None and core_rect.x0 >= left_div_x - 4:
                zone_x0 = max(zone_x0, left_div_x + 2.0)
            if right_div_x is not None and core_rect.x1 <= right_div_x + 4:
                zone_x1 = min(zone_x1, right_div_x - 2.0)

        zone_y0 = max(0.0, core_rect.y0 - pad_y_top)
        zone_y1 = min(ph, core_rect.y1 + pad_y_bot)

        # Clamp vertical label zone at nearby prose lines or Fig. caption
        for pb in prose_y_bounds:
            if pb.x1 > zone_x0 and pb.x0 < zone_x1:
                if pb.y1 <= core_rect.y0 + 2 and pb.y1 > zone_y0:
                    zone_y0 = pb.y1 + 1.0
                elif pb.y0 >= core_rect.y1 - 2 and pb.y0 < zone_y1:
                    zone_y1 = pb.y0 - 1.0

        for sp in spans:
            txt = sp["text"].strip()
            if re.match(r"^(?:Fig\.?|Figure|Table)\s*\d+", txt, re.IGNORECASE):
                sb = sp["bbox"]
                if sb.y0 >= core_rect.y1 - 4 and sb.y0 < zone_y1 + 20:
                    zone_y1 = min(zone_y1, sb.y0 - 1.0)

        expand_for_labels = fitz.Rect(zone_x0, zone_y0, max(zone_x0 + 1.0, zone_x1), max(zone_y0 + 1.0, zone_y1))
        union_rect = fitz.Rect(core_rect)
        absorbed_labels: list[fitz.Rect] = []

        for sp in spans:
            txt = sp["text"].strip()
            if not txt:
                continue
            if re.match(r"^(?:Fig\.?|Figure|Table)\s*\d+", txt, re.IGNORECASE):
                continue
            sp_rect = sp["bbox"]
            # Stay clear of sidebar/running headers
            if sp_rect.y0 < ph * 0.085 or sp_rect.y1 > ph * 0.92:
                continue
            if is_sidebar and sp_rect.x0 > (left_div_x or pw) and sp_rect.x1 < (right_div_x or 0):
                continue
            if not expand_for_labels.intersects(sp_rect):
                continue

            is_inside = union_rect.contains(sp_rect) or (
                (union_rect & sp_rect).get_area() > sp_rect.get_area() * 0.25
            )
            # Only absorb short annotation labels (never prose paragraphs or dotted answer blanks)
            if txt.count(".") >= 6:
                continue
            is_short_label = len(txt) <= 44 and sp["size"] <= 11.2
            is_badge_text = not is_substantial_figure and len(txt) <= 6 and is_inside
            is_sidebar_caption = is_sidebar and txt.lower() in ("note", "notes", "n", "s")
            if is_inside or is_sidebar_caption or (is_substantial_figure and not is_sidebar and is_short_label) or is_badge_text:
                absorbed_labels.append(sp_rect)
                union_rect |= sp_rect

        final_rect = fitz.Rect(
            max(0.0, union_rect.x0 - 3.0),
            max(0.0, union_rect.y0 - 3.0),
            min(pw, union_rect.x1 + 3.0),
            min(ph, union_rect.y1 + 3.0),
        )
        if final_rect.width >= 16 and final_rect.height >= 16:
            diagram_regions.append((final_rect, absorbed_labels))

    # Merge any overlapping diagram regions produced after label expansion
    merged: list[tuple[fitz.Rect, list[fitz.Rect]]] = []
    for rect, labels in sorted(diagram_regions, key=lambda item: (item[0].y0, item[0].x0)):
        if merged and merged[-1][0].intersects(rect):
            prev_rect, prev_labels = merged[-1]
            merged[-1] = (prev_rect | rect, prev_labels + labels)
        else:
            merged.append((rect, labels))
    return merged


def _bake_diagrams_into_working_pdf(
    orig_doc: fitz.Document,
    render_dpi: int = 260,
) -> tuple[bytes, int, list[_ScriptHint]]:
    """Create a working PDF where composite vector diagrams are baked as high-DPI PNGs.

    Returns `(working_pdf_bytes, diagrams_preserved_count, script_hints)`.
    """
    work_doc = fitz.open()
    work_doc.insert_pdf(orig_doc)
    diagrams_count = 0
    all_script_hints: list[_ScriptHint] = []
    scale = max(2.0, min(render_dpi / 72.0, 4.5))
    mat = fitz.Matrix(scale, scale)

    try:
        for idx in range(len(orig_doc)):
            orig_page = orig_doc[idx]
            work_page = work_doc[idx]
            all_script_hints.extend(_detect_script_hints(orig_page, idx))

            regions = _detect_diagram_regions(orig_page)
            if not regions:
                continue

            baked_images: list[tuple[fitz.Rect, bytes]] = []
            for fig_rect, label_rects in regions:
                pix = orig_page.get_pixmap(clip=fig_rect, matrix=mat, alpha=False)
                baked_images.append((fig_rect, pix.tobytes("png")))
                # Redact interior labels + vector artwork covered by fig_rect without touching
                # outside prose or page-spanning chrome lines.
                inner_redact = fitz.Rect(
                    fig_rect.x0 + 0.5,
                    fig_rect.y0 + 0.5,
                    max(fig_rect.x0 + 1.0, fig_rect.x1 - 0.5),
                    max(fig_rect.y0 + 1.0, fig_rect.y1 - 0.5),
                )
                work_page.add_redact_annot(inner_redact, fill=None)
                for lrect in label_rects:
                    work_page.add_redact_annot(lrect, fill=None)
                diagrams_count += 1

            work_page.apply_redactions(
                images=fitz.PDF_REDACT_IMAGE_REMOVE,
                graphics=fitz.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
            )
            for fig_rect, png_bytes in baked_images:
                work_page.insert_image(fig_rect, stream=png_bytes, keep_proportion=False)

        return work_doc.tobytes(garbage=2, deflate=True), diagrams_count, all_script_hints
    finally:
        work_doc.close()


def _normalize_run_bullets(paragraph: Any, stats: ConversionStats) -> None:
    """Fix Wingdings/ZapfDingbats/PUA bullet artifacts (including leaked 'z' bullets)."""
    runs = list(paragraph.runs)
    if not runs:
        return

    # 1. Fix symbol-font runs or PUA characters anywhere in the paragraph
    for run in runs:
        font_name = (run.font.name or "").lower()
        txt = run.text or ""
        if not txt:
            continue
        is_sym_font = any(h in font_name for h in _SYMBOL_FONT_HINTS)
        has_pua = any(ch in _PUA_BULLET_CHARS for ch in txt)
        if is_sym_font:
            stripped = txt.strip()
            if stripped in _BULLET_CHAR_MAP:
                run.text = txt.replace(stripped, _BULLET_CHAR_MAP[stripped])
                run.font.name = "Calibri"
                stats.bullets_fixed += 1
        elif has_pua:
            new_txt = txt
            for ch in _PUA_BULLET_CHARS:
                if ch in new_txt and ch != "•":
                    new_txt = new_txt.replace(ch, "•")
            if new_txt != txt:
                run.text = new_txt
                stats.bullets_fixed += 1

    # 2. Fix leaked ASCII 'z' bullet prefixes at paragraph start OR after soft line breaks
    #    (pdf2docx sometimes merges consecutive list lines into one paragraph with '\n').
    full_text = paragraph.text or ""
    if re.search(r"(?:^|\n)\s*z(?:\t+|\s{2,})[A-Za-z0-9(\[]|(?:^|\n)\s*z\s+[A-Z]", full_text):
        at_line_start = True
        for run in runs:
            txt = run.text or ""
            if not txt:
                continue
            if at_line_start:
                if txt.strip() == "z":
                    run.text = txt.replace("z", "•", 1) + (" " if not txt.endswith((" ", "\t")) else "")
                    stats.bullets_fixed += 1
                else:
                    cleaned, count = re.subn(r"^(\s*)z(\t+|\s+)(?=[A-Za-z0-9(\[])", r"\1• ", txt, count=1)
                    if count:
                        txt = cleaned
                        run.text = txt
                        stats.bullets_fixed += count
            # Also handle embedded newlines inside the same run
            if "\n" in run.text:
                cleaned_inner, inner_count = re.subn(
                    r"(\n\s*)z(\t+|\s+)(?=[A-Za-z0-9(\[])",
                    r"\1• ",
                    run.text,
                )
                if inner_count:
                    run.text = cleaned_inner
                    stats.bullets_fixed += inner_count
            at_line_start = run.text.endswith("\n") or any(
                br.tag.endswith("br") for br in run._r.iter()
            )


def _apply_chemical_and_hint_scripts(
    paragraph: Any,
    script_hints: list[_ScriptHint],
    stats: ConversionStats,
) -> None:
    """Restore subscripts/superscripts on runs matching PDF geometric hints or formulas."""
    hint_subs = {h.text for h in script_hints if h.kind == "sub"}
    hint_sups = {h.text for h in script_hints if h.kind == "sup"}

    for run in list(paragraph.runs):
        txt = run.text or ""
        stripped = txt.strip()
        if not stripped:
            continue
        if run.font.subscript or run.font.superscript:
            continue
        sz = run.font.size.pt if run.font.size else None
        # Only convert short numeric/charge runs that were already rendered smaller or match hints
        if len(stripped) <= 4 and sz is not None and sz <= 8.5:
            if stripped in hint_subs and re.fullmatch(r"[0-9+\-]+", stripped):
                run.font.subscript = True
                stats.subscripts_restored += 1
            elif stripped in hint_sups and re.fullmatch(r"[0-9+\-°]+", stripped):
                run.font.superscript = True
                stats.subscripts_restored += 1


def _repair_paragraph_xml(paragraph: Any, compact_layout: bool) -> None:
    """Relax overly rigid line spacing and clip-prone negative indents."""
    p_pr = paragraph._p.find(qn("w:pPr"))
    if p_pr is None:
        return

    has_inline_img = bool(paragraph._p.xpath(".//wp:inline"))
    spacing = p_pr.find(qn("w:spacing"))
    if spacing is not None:
        if has_inline_img:
            # Never let exact or tight (<240) line spacing clip an inline image in Word/Writer
            spacing.set(qn("w:lineRule"), "auto")
            lval = spacing.get(qn("w:line"))
            if not lval or (lval.isdigit() and int(lval) < 240):
                spacing.set(qn("w:line"), "240")
        else:
            if spacing.get(qn("w:lineRule")) == "exact":
                spacing.set(qn("w:lineRule"), "atLeast")
            if compact_layout:
                for attr in ("w:before", "w:after"):
                    val = spacing.get(qn(attr))
                    if val and val.isdigit():
                        ival = int(val)
                        if ival > 30:
                            spacing.set(qn(attr), str(min(120, int(ival * 0.72))))
                lval = spacing.get(qn("w:line"))
                if lval and lval.isdigit() and int(lval) > 200 and spacing.get(qn("w:lineRule")) in (None, "atLeast", "auto"):
                    spacing.set(qn("w:line"), str(max(195, int(int(lval) * 0.90))))

    ind = p_pr.find(qn("w:ind"))
    if ind is not None:
        right = ind.get(qn("w:right"))
        if right and right.lstrip("-").isdigit() and int(right) < 0:
            ind.set(qn("w:right"), "0")


def _repair_table_xml(table: Any, max_content_width_dxa: int, stats: ConversionStats) -> None:
    """Prevent table text clipping, page splits, and horizontal overflow."""
    tbl_pr = table._tbl.find(qn("w:tblPr"))
    if tbl_pr is not None:
        tbl_w = tbl_pr.find(qn("w:tblW"))
        if tbl_w is not None and tbl_w.get(qn("w:type")) == "dxa":
            w_val = tbl_w.get(qn("w:w"))
            if w_val and w_val.isdigit() and int(w_val) > max_content_width_dxa:
                tbl_w.set(qn("w:w"), str(max_content_width_dxa))

    # Sync gridCol widths from actual cell tcW widths when pdf2docx emitted dummy equal splits
    tbl_grid = table._tbl.find(qn("w:tblGrid"))
    scale_ratio = 1.0
    if tbl_grid is not None:
        cols = tbl_grid.findall(qn("w:gridCol"))
        ncols = len(cols)
        if ncols > 0 and table.rows:
            inferred_widths: list[int] = [0] * ncols
            for row in table.rows:
                tcs = row._tr.findall(qn("w:tc"))
                g_idx = 0
                for tc in tcs:
                    tc_pr = tc.find(qn("w:tcPr"))
                    g_span = 1
                    cw = 0
                    if tc_pr is not None:
                        span_el = tc_pr.find(qn("w:gridSpan"))
                        if span_el is not None and (span_el.get(qn("w:val")) or "").isdigit():
                            g_span = max(1, int(span_el.get(qn("w:val"))))
                        tc_w = tc_pr.find(qn("w:tcW"))
                        if tc_w is not None and tc_w.get(qn("w:type")) == "dxa":
                            w_str = tc_w.get(qn("w:w"), "0") or "0"
                            if w_str.isdigit():
                                cw = int(w_str)
                    if g_span == 1 and g_idx < ncols and cw > 0:
                        inferred_widths[g_idx] = max(inferred_widths[g_idx], cw)
                    g_idx += g_span
            if all(w > 0 for w in inferred_widths):
                for col, iw in zip(cols, inferred_widths):
                    col.set(qn("w:w"), str(iw))

        col_widths = [int(c.get(qn("w:w"), "0") or 0) for c in cols]
        total_w = sum(col_widths)
        if total_w > max_content_width_dxa and total_w > 0:
            scale_ratio = max_content_width_dxa / total_w
            for col, cw in zip(cols, col_widths):
                col.set(qn("w:w"), str(max(360, int(cw * scale_ratio))))

    for r_idx, row in enumerate(table.rows):
        tr_pr = row._tr.find(qn("w:trPr"))
        if tr_pr is None:
            tr_pr = OxmlElement("w:trPr")
            row._tr.insert(0, tr_pr)

        # Never allow exact row height to chop wrapped cell text, and trim bloated
        # multi-inch minimum row heights that force empty overflow pages.
        tr_height = tr_pr.find(qn("w:trHeight"))
        if tr_height is not None:
            if tr_height.get(qn("w:hRule")) == "exact":
                tr_height.set(qn("w:hRule"), "atLeast")
            h_val = tr_height.get(qn("w:val"), "")
            if h_val.isdigit() and int(h_val) > 900:
                tr_height.set(qn("w:val"), str(int(int(h_val) * 0.82)))

        if tr_pr.find(qn("w:cantSplit")) is None:
            tr_pr.append(OxmlElement("w:cantSplit"))
        if r_idx == 0 and tr_pr.find(qn("w:tblHeader")) is None and len(table.rows) > 1:
            tr_pr.append(OxmlElement("w:tblHeader"))

        for cell in row.cells:
            tc_pr = cell._tc.find(qn("w:tcPr"))
            if tc_pr is not None and scale_ratio < 1.0:
                tc_w = tc_pr.find(qn("w:tcW"))
                if tc_w is not None and tc_w.get(qn("w:type")) == "dxa":
                    cw = int(tc_w.get(qn("w:w"), "0") or 0)
                    if cw > 0:
                        tc_w.set(qn("w:w"), str(max(360, int(cw * scale_ratio))))

    stats.tables_repaired += 1


def _set_anchor_wrap(anchor: Any, mode: str) -> None:
    """Replace ``wp:wrapNone`` on a DrawingML anchor with TopAndBottom or Square wrap."""
    for child_tag in ("wp:wrapNone", "wp:wrapSquare", "wp:wrapTight", "wp:wrapThrough", "wp:wrapTopAndBottom"):
        old = anchor.find(qn(child_tag))
        if old is not None:
            anchor.remove(old)

    if mode == "topAndBottom":
        el = OxmlElement("wp:wrapTopAndBottom")
        el.set("distT", "57150")
        el.set("distB", "57150")
        el.set("distL", "0")
        el.set("distR", "0")
    elif mode == "square":
        el = OxmlElement("wp:wrapSquare")
        el.set("wrapText", "bothSides")
        el.set("distT", "38100")
        el.set("distB", "38100")
        el.set("distL", "57150")
        el.set("distR", "57150")
    else:
        el = OxmlElement("wp:wrapNone")

    doc_pr = anchor.find(qn("wp:docPr"))
    if doc_pr is not None:
        doc_pr.addprevious(el)
    else:
        anchor.append(el)


def _repair_anchor_images_and_zorder(doc: Document) -> None:
    """Prevent white-canvas overlays and fix text wrapping around diagram anchors."""
    from PIL import Image

    part = doc.part
    body = doc.element.body
    anchors = body.xpath(".//wp:anchor")
    if not anchors:
        return

    white_fixed_rids: set[str] = set()
    for anchor in anchors:
        ext = anchor.find(qn("wp:extent"))
        if ext is None:
            continue
        cx = int(ext.get("cx", "0") or 0)
        cy = int(ext.get("cy", "0") or 0)
        w_in = cx / 914400.0
        h_in = cy / 914400.0
        pos_h = anchor.find(qn("wp:positionH"))
        off_h = pos_h.find(qn("wp:posOffset")) if pos_h is not None else None
        px_in = int(off_h.text) / 914400.0 if (off_h is not None and off_h.text and off_h.text.lstrip("-").isdigit()) else 2.0

        blip = anchor.xpath(".//a:blip")
        rid = blip[0].get(qn("r:embed")) if blip else None

        # Large page-covering anchor: transparentize white canvas & keep behind text
        if (w_in >= 4.0 and h_in >= 5.0) or h_in >= 7.0:
            if rid and rid in part.rels and rid not in white_fixed_rids:
                try:
                    img_part = part.rels[rid].target_part
                    im = Image.open(io.BytesIO(img_part.blob)).convert("RGBA")
                    thumb = im.resize((64, 64))
                    white_px = sum(1 for r, g, b, _a in thumb.getdata() if r > 240 and g > 240 and b > 240)
                    if white_px / (64 * 64) >= 0.70:
                        px = im.getdata()
                        new_px = [
                            (255, 255, 255, 0) if (r > 242 and g > 242 and b > 242) else (r, g, b, a)
                            for (r, g, b, a) in px
                        ]
                        im.putdata(new_px)
                        buf = io.BytesIO()
                        im.save(buf, format="PNG")
                        img_part._blob = buf.getvalue()
                        white_fixed_rids.add(rid)
                except Exception:
                    pass
        else:
            # Promote non-background diagrams & content icons and give them non-overlapping wrap
            anchor.set("behindDoc", "0")
            anchor.set("relativeHeight", "251660288")
            is_margin_sidebar = (px_in < 1.35 or px_in > 6.5) and w_in < 1.5
            if not is_margin_sidebar:
                if w_in >= 1.6 and h_in >= 0.35:
                    _set_anchor_wrap(anchor, "topAndBottom")
                elif 0.35 <= w_in < 1.6 and 0.35 <= h_in < 1.5:
                    _set_anchor_wrap(anchor, "square")


def _remove_blank_pages_and_orphan_breaks(doc: Document, stats: ConversionStats) -> None:
    """Strip empty paragraphs and redundant page breaks that create blank pages."""
    body = doc.element.body
    children = list(body)
    prev_was_page_break = False

    for el in children:
        tag = el.tag.split("}")[-1]
        if tag != "p":
            prev_was_page_break = False
            continue

        has_drawing = bool(el.xpath(".//w:drawing|.//w:pict"))
        text_content = "".join(el.itertext()).strip()
        br_nodes = el.xpath('.//w:br[@w:type="page"]')
        has_sect_pr = bool(el.xpath("./w:pPr/w:sectPr"))

        # Empty paragraph with no drawing and no section break
        if not text_content and not has_drawing and not has_sect_pr:
            if br_nodes:
                if prev_was_page_break or el is children[0]:
                    body.remove(el)
                    stats.blank_pages_removed += 1
                    continue
                prev_was_page_break = True
            else:
                idx = children.index(el)
                next_has_sect = idx + 1 < len(children) and bool(children[idx + 1].xpath("./w:pPr/w:sectPr"))
                if prev_was_page_break or next_has_sect:
                    body.remove(el)
                    stats.blank_pages_removed += 1
                    continue
        elif has_sect_pr and not text_content and not has_drawing:
            # Keep section-break paragraph 1pt tall so it never wraps onto an extra blank page
            p_pr = el.find(qn("w:pPr"))
            if p_pr is not None:
                sp = p_pr.find(qn("w:spacing"))
                if sp is None:
                    sp = OxmlElement("w:spacing")
                    p_pr.append(sp)
                sp.set(qn("w:before"), "0")
                sp.set(qn("w:after"), "0")
                sp.set(qn("w:line"), "20")
                sp.set(qn("w:lineRule"), "exact")
            prev_was_page_break = True
        else:
            prev_was_page_break = False

    # Clean leading empty paragraphs again
    while doc.paragraphs and not doc.paragraphs[0].text.strip():
        p_el = doc.paragraphs[0]._element
        if p_el.xpath(".//w:drawing|.//w:pict|.//w:sectPr"):
            break
        p_el.getparent().remove(p_el)


def _postprocess_docx(
    docx_bytes: bytes,
    script_hints: list[_ScriptHint],
    stats: ConversionStats,
    fix_formatting: bool = True,
    compact_layout: bool = True,
    ai_enhance: bool = True,
) -> bytes:
    """Apply comprehensive XML cleanup and optional AI/ML formatting polish."""
    from docx.shared import Inches

    doc = Document(io.BytesIO(docx_bytes))

    # Tighten top/bottom margins gently across all sections on compact pages to curb spillover
    if compact_layout:
        for s in doc.sections:
            if s.top_margin and s.top_margin > Inches(0.45):
                s.top_margin = max(Inches(0.32), int(s.top_margin * 0.75))
            elif s.top_margin and s.top_margin > Inches(0.10):
                s.top_margin = max(Inches(0.08), int(s.top_margin * 0.80))
            if s.bottom_margin and s.bottom_margin > Inches(0.45):
                s.bottom_margin = max(Inches(0.30), int(s.bottom_margin * 0.75))
            elif s.bottom_margin and s.bottom_margin > Inches(0.08):
                s.bottom_margin = max(Inches(0.06), int(s.bottom_margin * 0.75))

    sec = doc.sections[0]
    printable_dxa = int((sec.page_width - sec.left_margin - sec.right_margin) / 914400 * 1440)
    printable_dxa = max(6000, printable_dxa)

    _repair_anchor_images_and_zorder(doc)

    plain_prose_candidates: list[Any] = []
    for p in doc.paragraphs:
        if fix_formatting:
            _normalize_run_bullets(p, stats)
            _apply_chemical_and_hint_scripts(p, script_hints, stats)
        _repair_paragraph_xml(p, compact_layout=compact_layout)
        # Collect plain multi-word prose paragraphs (no drawings, no sub/sup) for optional AI cleanup
        if ai_enhance and not p._p.xpath(".//w:drawing|.//w:pict"):
            txt = (p.text or "").strip()
            has_scripts = any(r.font.subscript or r.font.superscript for r in p.runs)
            if len(txt) >= 35 and len(p.runs) == 1 and not has_scripts:
                plain_prose_candidates.append(p)

    if ai_enhance:
        stats.ai_enhanced = True
        if plain_prose_candidates:
            from .ai_conversion_enhancer import ai_refine_paragraphs

            refined, provider = ai_refine_paragraphs(
                [p.text for p in plain_prose_candidates], context_label="PDF-to-Word document"
            )
            if len(refined) == len(plain_prose_candidates):
                for p, new_txt in zip(plain_prose_candidates, refined):
                    if new_txt and p.runs:
                        p.runs[0].text = new_txt
                stats.ai_provider = provider

    for tbl in doc.tables:
        for row in tbl.rows:
            for cell in row.cells:
                for p in cell.paragraphs:
                    if fix_formatting:
                        _normalize_run_bullets(p, stats)
                        _apply_chemical_and_hint_scripts(p, script_hints, stats)
                    _repair_paragraph_xml(p, compact_layout=compact_layout)
        _repair_table_xml(tbl, printable_dxa, stats)

    if compact_layout:
        _remove_blank_pages_and_orphan_breaks(doc, stats)

    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def convert_pdf_to_docx_advanced(
    data: bytes,
    mode: str = "advanced",
    use_ocr: bool = False,
    preserve_diagrams: bool = True,
    fix_formatting: bool = True,
    compact_layout: bool = True,
    ai_enhance: bool = True,
) -> tuple[PdfResult, ConversionStats]:
    """Convert PDF bytes to an editable, high-fidelity DOCX with diagnostics.

    Modes:
    - 'advanced' (default): Composite vector diagram baking + pdf2docx + XML/AI repair.
    - 'layout': Strict pdf2docx layout conversion + XML repair.
    - 'editable': Flow-focused editable text & tables without diagram raster baking.
    - 'ocr': OpenCV deskewed OCR + CV table extraction + AI cleanup for scanned PDFs.
    """
    effective_mode = "ocr" if use_ocr else (mode or "advanced")
    stats = ConversionStats(mode=effective_mode)

    source_doc = _open(data)
    try:
        if source_doc.needs_pass:
            raise PdfOperationError("This PDF is password-protected. Unlock it first.")
        stats.pages_converted = len(source_doc)

        if effective_mode == "ocr":
            return _convert_with_ocr(source_doc, stats, ai_enhance=ai_enhance), stats

        working_pdf_bytes = data
        script_hints: list[_ScriptHint] = []
        if effective_mode == "advanced" and preserve_diagrams:
            working_pdf_bytes, diagrams_count, script_hints = _bake_diagrams_into_working_pdf(source_doc)
            stats.diagrams_preserved = diagrams_count
        else:
            for idx, page in enumerate(source_doc):
                script_hints.extend(_detect_script_hints(page, idx))

        # Tuned pdf2docx parameters: keep min_svg_gap tight (2.0) so page chrome
        # lines don't bridge to tables/figures, and boost connected_border_tolerance
        # so multi-row tables with tiny stroke gaps stay parsed as real lattice tables.
        conv_settings = {
            "min_svg_gap_dx": 2.0,
            "min_svg_gap_dy": 2.0,
            "connected_border_tolerance": 1.5,
            "clip_image_res_ratio": 4.0,
            "page_margin_factor_top": 0.25 if compact_layout else 0.5,
            "page_margin_factor_bottom": 0.25 if compact_layout else 0.5,
            "delete_end_line_hyphen": True,
            "list_not_table": True,
            "line_break_free_space_ratio": 0.12,
        }

        try:
            from pdf2docx import Converter

            with tempfile.TemporaryDirectory() as tmpdir:
                pdf_path = Path(tmpdir) / "input.pdf"
                docx_path = Path(tmpdir) / "output.docx"
                pdf_path.write_bytes(working_pdf_bytes)
                cv = Converter(str(pdf_path))
                try:
                    cv.convert(str(docx_path), **conv_settings)
                finally:
                    cv.close()
                if docx_path.exists() and docx_path.stat().st_size > 0:
                    repaired = _postprocess_docx(
                        docx_path.read_bytes(),
                        script_hints=script_hints,
                        stats=stats,
                        fix_formatting=fix_formatting,
                        compact_layout=compact_layout,
                        ai_enhance=ai_enhance,
                    )
                    return (
                        PdfResult(
                            repaired,
                            "converted.docx",
                            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        ),
                        stats,
                    )
        except Exception as exc:
            stats.warnings.append(f"Layout converter fell back to structured block extraction ({exc}).")

        # Fallback: structured PyMuPDF block + image extraction
        return _convert_fallback_blocks(source_doc, stats), stats
    finally:
        source_doc.close()


def _convert_with_ocr(document: fitz.Document, stats: ConversionStats, ai_enhance: bool = True) -> PdfResult:
    from docx.shared import Inches, Pt, RGBColor
    from .ai.services.ocr_service import extract_text_with_ocr
    from .ai_conversion_enhancer import (
        ai_refine_paragraphs,
        classify_line_role,
        extract_cv_table_text,
        preprocess_image_for_ocr,
    )

    output = Document()
    normal_style = output.styles["Normal"]
    normal_style.font.name = "Calibri"
    normal_style.font.size = Pt(10.5)

    for page_index, page in enumerate(document):
        if page_index:
            output.add_page_break()
        text = page.get_text("text").strip()
        cleaned_png: bytes | None = None
        if len(text) < 25:
            pix = page.get_pixmap(dpi=210, alpha=False)
            cleaned_png, _ = preprocess_image_for_ocr(pix.tobytes("png"))

            # Try OpenCV morphological table extraction first on scanned pages
            cv_rows = extract_cv_table_text(cleaned_png)
            if cv_rows:
                stats.cv_tables_detected += 1
                ncols = max(len(r) for r in cv_rows)
                tbl = output.add_table(rows=len(cv_rows), cols=ncols)
                tbl.style = "Table Grid"
                for ri, rvals in enumerate(cv_rows):
                    for ci in range(ncols):
                        val = rvals[ci] if ci < len(rvals) else ""
                        cell = tbl.rows[ri].cells[ci]
                        cell.text = val
                        if ri == 0 and cell.paragraphs and cell.paragraphs[0].runs:
                            cell.paragraphs[0].runs[0].bold = True

            ocr_txt, _ = extract_text_with_ocr(cleaned_png)
            if ocr_txt.strip():
                text = ocr_txt.strip()

        if not text:
            pix = page.get_pixmap(dpi=160, alpha=False)
            output.add_picture(io.BytesIO(cleaned_png or pix.tobytes("png")), width=Inches(6.2))
            stats.diagrams_preserved += 1
        else:
            raw_lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
            if ai_enhance and raw_lines:
                raw_lines, provider = ai_refine_paragraphs(raw_lines, context_label=f"OCR page {page_index + 1}")
                stats.ai_enhanced = True
                stats.ai_provider = provider
            for ln in raw_lines:
                role = classify_line_role(ln, 11.0, 10.5, ln.isupper())
                if role == "h1":
                    h = output.add_heading(ln, level=1)
                    if h.runs:
                        h.runs[0].font.color.rgb = RGBColor(13, 64, 115)
                elif role == "h2":
                    h = output.add_heading(ln, level=2)
                    if h.runs:
                        h.runs[0].font.color.rgb = RGBColor(4, 99, 194)
                else:
                    p = output.add_paragraph(ln)
                    _normalize_run_bullets(p, stats)
    stream = io.BytesIO()
    output.save(stream)
    return PdfResult(
        stream.getvalue(),
        "converted-ocr.docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


def _convert_fallback_blocks(document: fitz.Document, stats: ConversionStats) -> PdfResult:
    from docx.shared import Inches

    output = Document()
    for page_index, page in enumerate(document):
        if page_index:
            output.add_page_break()
        for block in page.get_text("blocks"):
            text = str(block[4]).strip()
            if text:
                p = output.add_paragraph(text)
                _normalize_run_bullets(p, stats)
        for image in page.get_images(full=True):
            try:
                image_data = document.extract_image(image[0])["image"]
                output.add_picture(io.BytesIO(image_data), width=Inches(5.8))
            except Exception:
                continue
    stream = io.BytesIO()
    output.save(stream)
    return PdfResult(
        stream.getvalue(),
        "converted.docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


def render_docx_preview(docx_bytes: bytes, max_blocks: int = 250) -> dict[str, Any]:
    """Generate a structured, self-contained HTML preview of a DOCX file."""
    doc = Document(io.BytesIO(docx_bytes))
    part = doc.part

    # Map relationship IDs to embedded data URIs
    rel_images: dict[str, str] = {}
    for rel_id, rel in part.rels.items():
        if "image" in rel.reltype:
            try:
                raw = rel.target_part.blob
                ctype = getattr(rel.target_part, "content_type", "image/png") or "image/png"
                b64 = base64.b64encode(raw).decode("ascii")
                rel_images[rel_id] = f"data:{ctype};base64,{b64}"
            except Exception:
                continue

    def _render_paragraph_html(p: Any) -> str:
        chunks: list[str] = []
        # Extract inline images embedded inside runs
        for blip in p._p.xpath(".//a:blip"):
            embed_id = blip.get(qn("r:embed"))
            if embed_id and embed_id in rel_images:
                chunks.append(
                    f'<div class="docx-img-wrap"><img src="{rel_images[embed_id]}" '
                    f'style="max-width:100%;height:auto;border-radius:6px;margin:6px 0;" /></div>'
                )
        for run in p.runs:
            txt = html.escape(run.text or "")
            if not txt:
                continue
            if run.font.subscript:
                txt = f"<sub>{txt}</sub>"
            elif run.font.superscript:
                txt = f"<sup>{txt}</sup>"
            if run.bold:
                txt = f"<strong>{txt}</strong>"
            if run.italic:
                txt = f"<em>{txt}</em>"
            chunks.append(txt)
        inner = "".join(chunks).strip()
        if not inner:
            return ""
        style_name = (p.style.name or "").lower() if p.style else ""
        if style_name.startswith("heading 1"):
            return f"<h1>{inner}</h1>"
        if style_name.startswith("heading 2"):
            return f"<h2>{inner}</h2>"
        if style_name.startswith("heading"):
            return f"<h3>{inner}</h3>"
        return f"<p>{inner}</p>"

    html_parts: list[str] = []
    block_count = 0
    for child in doc.element.body:
        if block_count >= max_blocks:
            html_parts.append('<p class="truncated">Preview truncated for very long documents…</p>')
            break
        tag = child.tag.split("}")[-1]
        if tag == "p":
            from docx.text.paragraph import Paragraph

            rendered = _render_paragraph_html(Paragraph(child, doc))
            if rendered:
                html_parts.append(rendered)
                block_count += 1
        elif tag == "tbl":
            from docx.table import Table

            tbl = Table(child, doc)
            rows_html: list[str] = []
            for row in tbl.rows:
                cells_html = []
                for cell in row.cells:
                    cell_p = "".join(_render_paragraph_html(p) for p in cell.paragraphs)
                    cells_html.append(f"<td>{cell_p}</td>")
                rows_html.append(f"<tr>{''.join(cells_html)}</tr>")
            html_parts.append(f"<table>{''.join(rows_html)}</table>")
            block_count += 1

    return {
        "paragraph_count": len(doc.paragraphs),
        "table_count": len(doc.tables),
        "image_count": len(rel_images),
        "html": "\n".join(html_parts),
    }
