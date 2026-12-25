"""Page classification, header/footer/page-number detection, commercial engine hooks,
and LibreOffice round-trip SSIM/structural quality validation for PDF-to-Word.
"""

from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pymupdf as fitz
from docx import Document

# Running footer/header numeric token matching (e.g. "BIOLOGY 242", "Page 3 of 10", "243")
_STANDALONE_PAGE_NUM_RE = re.compile(r"^\s*(?:page\s+)?(\d{1,5})(?:\s+of\s+\d{1,5})?\s*$", re.IGNORECASE)
_EMBEDDED_PAGE_NUM_RE = re.compile(r"(?:^|\s)(\d{1,5})(?=\s|$)")


@dataclass
class PageClassification:
    """Layout profile for a single source PDF page."""

    page_index: int
    page_type: str  # native_text | scanned | hybrid | multi_column | table_heavy | image_heavy
    width_pt: float
    height_pt: float
    orientation: str
    text_chars: int
    image_count: int
    image_coverage: float
    table_count: int
    has_columns: bool
    is_scanned: bool
    suggested_strategy: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "page": self.page_index + 1,
            "page_type": self.page_type,
            "width_pt": round(self.width_pt, 1),
            "height_pt": round(self.height_pt, 1),
            "orientation": self.orientation,
            "text_chars": self.text_chars,
            "image_count": self.image_count,
            "image_coverage": round(self.image_coverage, 3),
            "table_count": self.table_count,
            "has_columns": self.has_columns,
            "is_scanned": self.is_scanned,
            "suggested_strategy": self.suggested_strategy,
        }


@dataclass
class ChromeBand:
    """Detected running header or footer text split into left/center/right zones."""

    left_text: str = ""
    center_text: str = ""
    right_text: str = ""
    has_page_num: bool = False
    page_num_side: str = ""  # "left" | "center" | "right" | ""

    @property
    def is_empty(self) -> bool:
        return not (self.left_text or self.center_text or self.right_text or self.has_page_num)


@dataclass
class ChromeSpec:
    """Document-level running header, footer, and page-numbering specification."""

    header_odd: ChromeBand = field(default_factory=ChromeBand)
    header_even: ChromeBand = field(default_factory=ChromeBand)
    footer_odd: ChromeBand = field(default_factory=ChromeBand)
    footer_even: ChromeBand = field(default_factory=ChromeBand)
    header_first: ChromeBand = field(default_factory=ChromeBand)
    footer_first: ChromeBand = field(default_factory=ChromeBand)
    different_odd_even: bool = False
    different_first_page: bool = False
    has_page_numbers: bool = False
    start_page_number: int = 1
    header_cutoff_ratio: float = 0.0
    footer_cutoff_ratio: float = 1.0
    header_margin_pt: float = 36.0
    footer_margin_pt: float = 36.0


def _detect_multi_column(page: fitz.Page) -> bool:
    """Detect whether a page has 2+ genuine side-by-side prose columns."""
    pw, ph = page.rect.width, page.rect.height
    if pw <= 10:
        return False
    blocks = []
    for b in page.get_text("blocks"):
        if b[6] != 0:
            continue
        x0, y0, x1, y1, txt = b[0], b[1], b[2], b[3], str(b[4]).strip()
        if y0 < ph * 0.11 or y1 > ph * 0.90:
            continue
        if len(txt) < 35:
            continue
        bw = x1 - x0
        if bw > pw * 0.58:
            return False
        blocks.append((x0, x1, y0, y1))

    if len(blocks) < 4:
        return False
    left_col = [b for b in blocks if b[1] <= pw * 0.52]
    right_col = [b for b in blocks if b[0] >= pw * 0.46]
    if len(left_col) < 2 or len(right_col) < 2:
        return False
    # Check vertical overlap between left and right columns
    l_y0, l_y1 = min(b[2] for b in left_col), max(b[3] for b in left_col)
    r_y0, r_y1 = min(b[2] for b in right_col), max(b[3] for b in right_col)
    overlap = min(l_y1, r_y1) - max(l_y0, r_y0)
    return overlap > ph * 0.18


def classify_pdf_page(page: fitz.Page, page_index: int) -> PageClassification:
    """Classify a single PDF page to select the optimal reconstruction strategy."""
    rect = page.rect
    pw, ph = max(1.0, rect.width), max(1.0, rect.height)
    page_area = pw * ph
    orientation = "landscape" if pw > ph else "portrait"
    text_chars = len(page.get_text("text").strip())

    img_rects: list[fitz.Rect] = []
    for img in page.get_images(full=True):
        try:
            for r in page.get_image_rects(img):
                if not r.is_empty:
                    img_rects.append(r & rect)
        except Exception:
            continue
    img_area = sum(r.get_area() for r in img_rects)
    image_coverage = min(1.0, img_area / page_area)

    table_count = 0
    table_area = 0.0
    try:
        found = page.find_tables()
        for t in getattr(found, "tables", []):
            if getattr(t, "row_count", 0) >= 2 and getattr(t, "col_count", 0) >= 2:
                tb = fitz.Rect(t.bbox)
                if tb.width > 80 and tb.height > 32:
                    table_count += 1
                    table_area += tb.get_area()
    except Exception:
        table_count = 0

    has_columns = _detect_multi_column(page)
    is_scanned = text_chars < 25 and (image_coverage >= 0.35 or len(img_rects) >= 1)

    if is_scanned:
        ptype = "scanned"
        strategy = "ocr_plus_cv_tables"
    elif image_coverage >= 0.45 and text_chars < 500:
        ptype = "image_heavy"
        strategy = "hybrid_visual_bake"
    elif table_count >= 1 and (table_area / page_area) >= 0.20:
        ptype = "table_heavy"
        strategy = "structured_table_preserve"
    elif has_columns:
        ptype = "multi_column"
        strategy = "column_ordered_flow"
    elif len(img_rects) >= 1:
        ptype = "hybrid"
        strategy = "native_text_plus_images"
    else:
        ptype = "native_text"
        strategy = "editable_flow"

    return PageClassification(
        page_index=page_index,
        page_type=ptype,
        width_pt=pw,
        height_pt=ph,
        orientation=orientation,
        text_chars=text_chars,
        image_count=len(img_rects),
        image_coverage=image_coverage,
        table_count=table_count,
        has_columns=has_columns,
        is_scanned=is_scanned,
        suggested_strategy=strategy,
    )


def _normalize_chrome_text(text: str) -> str:
    """Normalize digits so recurring headers/footers match across pages."""
    return re.sub(r"\s+", " ", re.sub(r"\b\d+\b", "#", text.strip())).strip()


def _split_band_zones(
    items: list[tuple[float, float, str]],
    page_width: float,
    expected_page_num: int | None = None,
) -> ChromeBand:
    """Assign top/bottom chrome text fragments into left, center, and right slots."""
    left_parts: list[str] = []
    center_parts: list[str] = []
    right_parts: list[str] = []
    has_pn = False
    pn_side = ""

    for x0, x1, raw in sorted(items, key=lambda t: t[0]):
        txt = re.sub(r"\s+", " ", raw).strip()
        if not txt:
            continue
        cx = (x0 + x1) * 0.5
        side = "left" if cx < page_width * 0.36 else ("right" if cx > page_width * 0.64 else "center")

        # Check standalone page number or leading/trailing matching page number token
        m_only = _STANDALONE_PAGE_NUM_RE.match(txt)
        if m_only and (expected_page_num is None or abs(int(m_only.group(1)) - expected_page_num) <= 2):
            has_pn = True
            pn_side = side
            continue

        cleaned = txt
        if expected_page_num is not None:
            pat = re.compile(rf"(?:^|\s){expected_page_num}(?=\s|$)")
            if pat.search(cleaned):
                has_pn = True
                pn_side = side
                cleaned = re.sub(rf"\s*\b{expected_page_num}\b\s*", " ", cleaned).strip()
        if not cleaned:
            continue
        if side == "left":
            left_parts.append(cleaned)
        elif side == "right":
            right_parts.append(cleaned)
        else:
            center_parts.append(cleaned)

    return ChromeBand(
        left_text="  ".join(left_parts),
        center_text="  ".join(center_parts),
        right_text="  ".join(right_parts),
        has_page_num=has_pn,
        page_num_side=pn_side,
    )


def _extract_edge_items(page: fitz.Page, is_top: bool, ratio: float) -> list[tuple[float, float, str, float, float]]:
    """Return `(x0, x1, text, y0, y1)` for lines inside top or bottom band."""
    ph = page.rect.height
    y_cut = ph * ratio
    items: list[tuple[float, float, str, float, float]] = []
    raw = page.get_text("dict")
    for block in raw.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            lx0, ly0, lx1, ly1 = line["bbox"]
            if is_top and ly1 <= y_cut + 2:
                txt = "".join(sp.get("text", "") for sp in line.get("spans", [])).strip()
                if txt:
                    items.append((lx0, lx1, txt, ly0, ly1))
            elif (not is_top) and ly0 >= y_cut - 2:
                txt = "".join(sp.get("text", "") for sp in line.get("spans", [])).strip()
                if txt:
                    items.append((lx0, lx1, txt, ly0, ly1))
    return items


def detect_running_headers_footers(doc: fitz.Document) -> ChromeSpec:
    """Detect recurring headers, footers (odd/even aware), and starting page number."""
    spec = ChromeSpec()
    n_pages = len(doc)
    if n_pages < 2:
        return spec

    top_ratio = 0.125
    bot_ratio = 0.915

    # Gather normalized line signatures across pages
    top_counts: Counter[str] = Counter()
    bot_counts: Counter[str] = Counter()
    per_page_top: list[list[tuple[float, float, str, float, float]]] = []
    per_page_bot: list[list[tuple[float, float, str, float, float]]] = []
    detected_nums: list[tuple[int, int]] = []  # (page_idx, number)

    for idx, page in enumerate(doc):
        pw, ph = page.rect.width, page.rect.height
        t_items = _extract_edge_items(page, is_top=True, ratio=top_ratio)
        b_items = _extract_edge_items(page, is_top=False, ratio=bot_ratio)
        # Filter out wide body text accidentally sitting near edge
        t_items = [it for it in t_items if (it[1] - it[0]) < pw * 0.72 and len(it[2]) <= 90]
        b_items = [it for it in b_items if (it[1] - it[0]) < pw * 0.72 and len(it[2]) <= 90]
        per_page_top.append(t_items)
        per_page_bot.append(b_items)

        for it in t_items:
            top_counts[_normalize_chrome_text(it[2])] += 1
        for it in b_items:
            bot_counts[_normalize_chrome_text(it[2])] += 1
            for m in _EMBEDDED_PAGE_NUM_RE.finditer(it[2]):
                val = int(m.group(1))
                if 1 <= val <= 9999:
                    detected_nums.append((idx, val))
                    break

    # Detect consistent sequential page numbering (e.g. 242, 243, 244...)
    if len(detected_nums) >= max(2, int(n_pages * 0.4)):
        starts = Counter(val - idx for idx, val in detected_nums)
        best_start, best_hits = starts.most_common(1)[0]
        if best_hits >= max(2, int(n_pages * 0.4)) and best_start >= 1:
            spec.has_page_numbers = True
            spec.start_page_number = best_start

    min_hits = max(2, int(n_pages * 0.45))
    valid_top_sigs = {k for k, v in top_counts.items() if v >= min_hits and len(k) >= 2}
    valid_bot_sigs = {k for k, v in bot_counts.items() if v >= min_hits and len(k) >= 2}

    # Include lone page-number lines in valid footer signatures
    if spec.has_page_numbers:
        valid_bot_sigs.add("#")
        valid_bot_sigs.add("Page #")
        valid_bot_sigs.add("PAGE #")

    def _pick_representative(is_odd_pages: bool, is_top: bool) -> tuple[ChromeBand, float]:
        source = per_page_top if is_top else per_page_bot
        sigs = valid_top_sigs if is_top else valid_bot_sigs
        best_items: list[tuple[float, float, str]] = []
        edge_y: list[float] = []
        best_idx = 0
        for idx in range(n_pages):
            page_is_odd = (idx % 2 == 0)  # 0-based idx 0 => PDF page 1 (odd)
            if n_pages >= 2 and page_is_odd != is_odd_pages:
                continue
            filtered = [it for it in source[idx] if _normalize_chrome_text(it[2]) in sigs]
            if not filtered:
                continue
            if len(filtered) > len(best_items):
                best_items = [(it[0], it[1], it[2]) for it in filtered]
                best_idx = idx
            for it in filtered:
                edge_y.append(it[4] if is_top else it[3])
        if not best_items:
            return ChromeBand(), (0.0 if is_top else doc[0].rect.height)
        exp_num = (spec.start_page_number + best_idx) if (spec.has_page_numbers and not is_top) else None
        band = _split_band_zones(best_items, doc[0].rect.width, expected_page_num=exp_num)
        y_bound = (max(edge_y) + 4.0) if is_top else (min(edge_y) - 4.0)
        return band, y_bound

    h_odd, h_odd_y = _pick_representative(True, True)
    h_even, h_even_y = _pick_representative(False, True)
    f_odd, f_odd_y = _pick_representative(True, False)
    f_even, f_even_y = _pick_representative(False, False)

    spec.header_odd = h_odd
    spec.header_even = h_even if not h_even.is_empty else h_odd
    spec.footer_odd = f_odd
    spec.footer_even = f_even if not f_even.is_empty else f_odd

    if (
        (h_odd.left_text != spec.header_even.left_text)
        or (h_odd.right_text != spec.header_even.right_text)
        or (f_odd.page_num_side != spec.footer_even.page_num_side)
        or (f_odd.left_text != spec.footer_even.left_text)
    ):
        spec.different_odd_even = True

    ph0 = doc[0].rect.height
    max_hy = max(h_odd_y, h_even_y) if (not h_odd.is_empty or not h_even.is_empty) else 0.0
    min_fy = min(f_odd_y, f_even_y) if (not f_odd.is_empty or not f_even.is_empty) else ph0
    if max_hy > 0:
        spec.header_cutoff_ratio = min(0.115, max_hy / ph0)
        spec.header_margin_pt = max(18.0, min(50.0, max_hy * 0.45))
    if min_fy < ph0:
        spec.footer_cutoff_ratio = max(0.89, min_fy / ph0)
        spec.footer_margin_pt = max(18.0, min(50.0, (ph0 - min_fy) * 0.48))

    # Check if page 1 genuinely omits headers/footers present on subsequent pages
    if n_pages >= 2 and not h_odd.is_empty:
        p0_hits = [it for it in per_page_top[0] if _normalize_chrome_text(it[2]) in valid_top_sigs]
        if not p0_hits:
            spec.different_first_page = True
            spec.header_first = ChromeBand()

    return spec


def try_commercial_docx_engine(pdf_bytes: bytes, mode: str = "visual") -> tuple[bytes | None, str]:
    """Optional adapter hook for commercial Aspose.PDF / ABBYY engines.

    Configured via ``PAPERFORGE_COMMERCIAL_DOCX_ENGINE=aspose`` (when licensed
    package is installed) or ``abbyy`` (external endpoint hook). Returns
    ``(docx_bytes, engine_name)`` or ``(None, "")``.
    """
    engine = (os.getenv("PAPERFORGE_COMMERCIAL_DOCX_ENGINE") or "").strip().lower()
    if not engine:
        return None, ""
    if engine == "aspose":
        try:
            import aspose.pdf as ap  # type: ignore[import-not-found]

            with tempfile.TemporaryDirectory(prefix="fms-aspose-") as tmp:
                in_p = Path(tmp) / "in.pdf"
                out_p = Path(tmp) / "out.docx"
                in_p.write_bytes(pdf_bytes)
                doc = ap.Document(str(in_p))
                opts = ap.DocSaveOptions()
                opts.format = ap.DocSaveOptions.DocFormat.DOC_X
                opts.mode = (
                    ap.DocSaveOptions.RecognitionMode.TEXTBOX
                    if mode == "visual"
                    else ap.DocSaveOptions.RecognitionMode.FLOW
                )
                doc.save(str(out_p), opts)
                if out_p.exists() and out_p.stat().st_size > 0:
                    return out_p.read_bytes(), "aspose-pdf"
        except Exception:
            return None, ""
    return None, ""


def _compute_ssim_gray(img_a: np.ndarray, img_b: np.ndarray) -> float:
    """Compute SSIM between two grayscale uint8 images without scikit-image."""
    if img_a.shape != img_b.shape:
        img_b = cv2.resize(img_b, (img_a.shape[1], img_a.shape[0]), interpolation=cv2.INTER_AREA)
    a = img_a.astype(np.float64)
    b = img_b.astype(np.float64)
    c1 = (0.01 * 255) ** 2
    c2 = (0.03 * 255) ** 2
    mu_a = cv2.GaussianBlur(a, (11, 11), 1.5)
    mu_b = cv2.GaussianBlur(b, (11, 11), 1.5)
    mu_a_sq = mu_a * mu_a
    mu_b_sq = mu_b * mu_b
    mu_ab = mu_a * mu_b
    sigma_a_sq = cv2.GaussianBlur(a * a, (11, 11), 1.5) - mu_a_sq
    sigma_b_sq = cv2.GaussianBlur(b * b, (11, 11), 1.5) - mu_b_sq
    sigma_ab = cv2.GaussianBlur(a * b, (11, 11), 1.5) - mu_ab
    num = (2 * mu_ab + c1) * (2 * sigma_ab + c2)
    den = (mu_a_sq + mu_b_sq + c1) * (sigma_a_sq + sigma_b_sq + c2)
    ssim_map = num / np.maximum(den, 1e-12)
    return float(max(0.0, min(1.0, np.mean(ssim_map))))


def _convert_docx_to_pdf_libreoffice(docx_bytes: bytes, timeout: int = 90) -> bytes | None:
    """Convert DOCX back to PDF via headless LibreOffice inside an isolated profile."""
    soffice = os.getenv("PAPERFORGE_LIBREOFFICE_PATH") or shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return None
    with tempfile.TemporaryDirectory(prefix="fms-qa-lo-") as tmp:
        tmp_dir = Path(tmp)
        profile_dir = tmp_dir / "profile"
        profile_dir.mkdir(parents=True, exist_ok=True)
        in_path = tmp_dir / "check.docx"
        out_path = tmp_dir / "check.pdf"
        in_path.write_bytes(docx_bytes)
        cmd = [
            soffice,
            f"-env:UserInstallation={profile_dir.as_uri()}",
            "--headless",
            "--convert-to",
            "pdf",
            "--outdir",
            str(tmp_dir),
            str(in_path),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        if proc.returncode == 0 and out_path.exists() and out_path.stat().st_size > 0:
            return out_path.read_bytes()
    return None


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", (text or "").lower())


def validate_docx_roundtrip(
    source_pdf_bytes: bytes,
    docx_bytes: bytes,
    *,
    run_libreoffice: bool = True,
    render_dpi: int = 84,
    image_based_pages: list[int] | None = None,
) -> dict[str, Any]:
    """Produce a comprehensive text, structural, and optional LibreOffice SSIM QA report."""
    report: dict[str, Any] = {
        "roundtrip_engine": "structural-only",
        "source_pages": 0,
        "output_pages": 0,
        "page_count_match": False,
        "text_recall": 0.0,
        "word_ratio": 0.0,
        "duplicate_warning": False,
        "mean_ssim": None,
        "paragraph_count": 0,
        "table_count": 0,
        "header_count": 0,
        "footer_count": 0,
        "media_count": 0,
        "page_number_fields": 0,
        "style_counts": {},
        "image_based_pages": list(image_based_pages or []),
        "per_page_ssim": [],
        "quality_score": 0,
        "status": "warning",
        "warnings": [],
    }

    # 1. Inspect source PDF text & pages
    src_doc = fitz.open(stream=source_pdf_bytes, filetype="pdf")
    try:
        report["source_pages"] = len(src_doc)
        src_texts = [pg.get_text("text") for pg in src_doc]
        src_all_tokens = _tokenize(" ".join(src_texts))
        src_counter = Counter(src_all_tokens)
        src_imgs_total = sum(len(pg.get_images(full=True)) for pg in src_doc)
    finally:
        src_doc.close()

    # 2. Inspect generated DOCX structure, styles, headers, footers, PAGE fields
    #    Include paragraphs nested inside layout/sidebar tables so sidebar pages report accurately.
    docx_doc = Document(io.BytesIO(docx_bytes))
    all_paras = list(docx_doc.paragraphs)
    for tbl in docx_doc.tables:
        for row in tbl.rows:
            for cell in row.cells:
                all_paras.extend(cell.paragraphs)
                for nested_tbl in cell.tables:
                    for nrow in nested_tbl.rows:
                        for ncell in nrow.cells:
                            all_paras.extend(ncell.paragraphs)

    non_empty_paras = [p for p in all_paras if (p.text or "").strip()]
    report["paragraph_count"] = len(non_empty_paras) if non_empty_paras else len(all_paras)
    report["table_count"] = len(docx_doc.tables)
    style_counts = Counter((p.style.name if p.style else "Normal") for p in non_empty_paras or all_paras)
    report["style_counts"] = dict(style_counts.most_common(8))

    out_text_parts = [p.text for p in all_paras]

    with zipfile.ZipFile(io.BytesIO(docx_bytes)) as zf:
        names = zf.namelist()
        headers = [n for n in names if n.startswith("word/header") and n.endswith(".xml")]
        footers = [n for n in names if n.startswith("word/footer") and n.endswith(".xml")]
        media = [n for n in names if n.startswith("word/media/")]
        report["header_count"] = len(headers)
        report["footer_count"] = len(footers)
        report["media_count"] = len(media)
        pn_hits = 0
        chrome_tokens_per_part: list[list[str]] = []
        for part_name in headers + footers:
            xml = zf.read(part_name).decode("utf-8", errors="ignore")
            pn_hits += xml.count("PAGE")
            txt = re.sub(r"<[^>]+>", " ", xml)
            part_toks = _tokenize(txt)
            # Exclude literal XML field placeholder token if present
            part_toks = [t for t in part_toks if t != "page"]
            chrome_tokens_per_part.append(part_toks)
        report["page_number_fields"] = pn_hits

        # Expand recurring header/footer text proportionally to pages so real Word
        # headers/footers are never penalized vs hardcoded repeated body text.
        n_src = max(1, report["source_pages"])
        if headers:
            h_reps = max(1, n_src // len(headers))
            for part_toks in chrome_tokens_per_part[: len(headers)]:
                out_text_parts.append(" ".join(part_toks * h_reps))
        if footers:
            f_reps = max(1, n_src // len(footers))
            for part_toks in chrome_tokens_per_part[len(headers) :]:
                out_text_parts.append(" ".join(part_toks * f_reps))
        # Account for dynamic PAGE field numbers rendered per page when pgNumType start is set
        if pn_hits > 0:
            start_num = 1
            try:
                sect_pr = docx_doc.sections[0]._sectPr
                pg_el = sect_pr.find("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}pgNumType")
                if pg_el is not None:
                    s_attr = pg_el.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}start")
                    if s_attr and s_attr.isdigit():
                        start_num = int(s_attr)
            except Exception:
                pass
            out_text_parts.append(" ".join(str(start_num + i) for i in range(n_src)))

    out_tokens = _tokenize(" ".join(out_text_parts))
    out_counter = Counter(out_tokens)
    matched = sum(min(cnt, out_counter.get(tok, 0)) for tok, cnt in src_counter.items())
    text_recall = matched / max(1, len(src_all_tokens)) if src_all_tokens else 1.0
    word_ratio = len(out_tokens) / max(1, len(src_all_tokens)) if src_all_tokens else 1.0
    report["text_recall"] = round(text_recall, 4)
    report["word_ratio"] = round(word_ratio, 4)

    if word_ratio > 1.28 and len(src_all_tokens) > 80:
        report["duplicate_warning"] = True
        report["warnings"].append(f"Possible duplicate text detected (output/source word ratio {word_ratio:.2f}).")
    if text_recall < 0.85 and len(src_all_tokens) > 50:
        report["warnings"].append(f"Some source text could not be matched in DOCX output (recall {text_recall * 100:.1f}%).")
    if src_imgs_total > 0 and report["media_count"] == 0:
        report["warnings"].append("Source PDF contains images that were not found in DOCX media.")

    # 3. Optional LibreOffice round-trip render comparison (SSIM + exact output page count)
    lo_pdf = None
    if run_libreoffice:
        try:
            lo_pdf = _convert_docx_to_pdf_libreoffice(docx_bytes)
        except Exception as exc:
            report["warnings"].append(f"Round-trip PDF visual validation skipped: {exc}")

    if lo_pdf:
        report["roundtrip_engine"] = "libreoffice"
        src_doc = fitz.open(stream=source_pdf_bytes, filetype="pdf")
        out_doc = fitz.open(stream=lo_pdf, filetype="pdf")
        try:
            report["output_pages"] = len(out_doc)
            report["page_count_match"] = len(out_doc) == len(src_doc)
            compare_n = min(len(src_doc), len(out_doc), 30)
            ssim_list: list[float] = []
            for idx in range(compare_n):
                p_src = src_doc[idx].get_pixmap(dpi=render_dpi, colorspace=fitz.csGRAY, alpha=False)
                p_out = out_doc[idx].get_pixmap(dpi=render_dpi, colorspace=fitz.csGRAY, alpha=False)
                arr_src = np.frombuffer(p_src.samples, dtype=np.uint8).reshape(p_src.height, p_src.width)
                arr_out = np.frombuffer(p_out.samples, dtype=np.uint8).reshape(p_out.height, p_out.width)
                score = _compute_ssim_gray(arr_src, arr_out)
                ssim_list.append(round(score, 4))
            report["per_page_ssim"] = ssim_list
            if ssim_list:
                report["mean_ssim"] = round(sum(ssim_list) / len(ssim_list), 4)
            if not report["page_count_match"]:
                report["warnings"].append(
                    f"Pagination shifted: source PDF has {len(src_doc)} page(s), rendered DOCX has {len(out_doc)} page(s)."
                )
        finally:
            src_doc.close()
            out_doc.close()
    else:
        report["output_pages"] = max(1, len(docx_doc.sections))

    # 4. Aggregate 0-100 quality score
    score = 0.0
    score += min(45.0, text_recall * 45.0)
    if report["roundtrip_engine"] == "libreoffice":
        mean_ssim = float(report["mean_ssim"] or 0.0)
        score += min(30.0, mean_ssim * 30.0)
        score += 15.0 if report["page_count_match"] else max(0.0, 15.0 - abs(report["output_pages"] - report["source_pages"]) * 3.0)
    else:
        # Structural score when LibreOffice isn't installed locally
        score += 22.0 if report["paragraph_count"] > 0 else 0.0
        score += 10.0 if (report["header_count"] > 0 or report["footer_count"] > 0 or report["source_pages"] < 2) else 5.0
        score += 8.0 if len(report["style_counts"]) > 1 else 2.0
    if not report["duplicate_warning"]:
        score += 10.0

    q_score = int(round(max(0.0, min(100.0, score))))
    report["quality_score"] = q_score
    report["status"] = "excellent" if q_score >= 86 else ("good" if q_score >= 70 else "warning")
    return report
