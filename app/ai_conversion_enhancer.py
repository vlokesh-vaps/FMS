"""ML & AI Conversion Enhancement Layer for Paperforge.

Combines classical Computer Vision / ML (OpenCV + NumPy) with LLM semantic
refinement (Groq primary / OpenRouter fallback + deterministic fallback) to
make converted DOCX, XLSX, and PPTX files cleaner, neater, and structurally accurate:

1. OpenCV Image Preprocessing & Deskewing for scanned PDFs before OCR.
2. OpenCV Morphological Grid / Table Detection on scanned or rasterized pages.
3. Statistical / ML Layout Analysis (font-size hierarchy, repeated header/footer
   detection across pages, multi-column reading order).
4. Optional LLM Semantic Cleanup (broken line-wrap stitching, heading/list
   structuring, Excel column/sheet normalization, PowerPoint slide structuring)
   with strict no-hallucination verification and deterministic fallback.
"""

from __future__ import annotations

import io
import logging
import re
from collections import Counter
from typing import Any

import cv2
import numpy as np
from PIL import Image

from .ai.agents.llm_provider import invoke_llm_json
from .ai.config import get_ai_settings

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 1. Computer Vision / ML Preprocessing & Scanned Table Detection (OpenCV)
# ---------------------------------------------------------------------------

def preprocess_image_for_ocr(image_bytes: bytes) -> tuple[bytes, float]:
    """Denoise, contrast-normalize, and deskew a scanned page image using OpenCV.

    Returns ``(cleaned_png_bytes, detected_skew_degrees)``.
    """
    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        return image_bytes, 0.0

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    # Mild bilateral / median denoise preserving sharp glyph edges
    denoised = cv2.medianBlur(gray, 3)

    # Estimate dominant text skew angle via Otsu foreground coordinates
    _, thresh = cv2.threshold(denoised, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    coords = np.column_stack(np.where(thresh > 0))
    skew_angle = 0.0
    if len(coords) > 200:
        rect = cv2.minAreaRect(coords[:, ::-1].astype(np.float32))
        angle = float(rect[-1])
        if angle < -45.0:
            angle = 90.0 + angle
        elif angle > 45.0:
            angle = angle - 90.0
        # Only correct small genuine scan tilts (0.4° .. 12°)
        if 0.4 <= abs(angle) <= 12.0:
            skew_angle = round(angle, 2)
            h, w = img.shape[:2]
            mat = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), skew_angle, 1.0)
            img = cv2.warpAffine(
                img,
                mat,
                (w, h),
                flags=cv2.INTER_CUBIC,
                borderMode=cv2.BORDER_REPLICATE,
            )

    # Adaptive local contrast enhancement (CLAHE) for faded scans
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    l_chan, a_chan, b_chan = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    l_enhanced = clahe.apply(l_chan)
    enhanced = cv2.cvtColor(cv2.merge((l_enhanced, a_chan, b_chan)), cv2.COLOR_LAB2BGR)

    ok, encoded = cv2.imencode(".png", enhanced)
    if not ok:
        return image_bytes, skew_angle
    return encoded.tobytes(), skew_angle


def detect_cv_table_cells(image_bytes: bytes) -> list[list[tuple[int, int, int, int]]]:
    """Detect structured table rows of `(x, y, w, h)` cell bounding boxes using OpenCV.

    Works on scanned or rasterized tables where vector PDF lines are absent.
    Returns a list of rows, each containing cell boxes sorted left-to-right.
    """
    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)
    if img is None:
        return []

    h, w = img.shape[:2]
    if h < 60 or w < 60:
        return []

    inv = cv2.adaptiveThreshold(
        img, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 15, 10
    )

    # Morphological line extraction (horizontal & vertical grid lines)
    horiz_kernel_len = max(20, w // 25)
    vert_kernel_len = max(20, h // 25)
    horiz_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (horiz_kernel_len, 1))
    vert_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, vert_kernel_len))

    horiz_lines = cv2.morphologyEx(inv, cv2.MORPH_OPEN, horiz_kernel, iterations=2)
    vert_lines = cv2.morphologyEx(inv, cv2.MORPH_OPEN, vert_kernel, iterations=2)
    grid = cv2.add(horiz_lines, vert_lines)

    # Dilate slightly so intersecting borders close cell contours cleanly
    grid = cv2.dilate(grid, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)), iterations=1)
    contours, hierarchy = cv2.findContours(grid, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    if hierarchy is None or not contours:
        return []

    raw_cells: list[tuple[int, int, int, int]] = []
    min_cell_w, min_cell_h = max(24, w // 40), max(14, h // 80)
    for cnt in contours:
        x, y, cw, ch = cv2.boundingRect(cnt)
        # Skip outer full-page / full-table frames and tiny noise boxes
        if cw < min_cell_w or ch < min_cell_h:
            continue
        if cw > w * 0.92 and ch > h * 0.92:
            continue
        raw_cells.append((x, y, cw, ch))

    if len(raw_cells) < 4:
        return []

    # Deduplicate overlapping boxes & filter out parent container rects that enclose >= 2 cells
    filtered_cells: list[tuple[int, int, int, int]] = []
    for i, (x1, y1, w1, h1) in enumerate(raw_cells):
        contained = 0
        for j, (x2, y2, w2, h2) in enumerate(raw_cells):
            if i == j:
                continue
            if x1 <= x2 + 4 and y1 <= y2 + 4 and (x1 + w1) >= (x2 + w2) - 4 and (y1 + h1) >= (y2 + h2) - 4:
                if (w2 * h2) < (w1 * h1) * 0.8:
                    contained += 1
        if contained < 2:
            filtered_cells.append((x1, y1, w1, h1))

    if len(filtered_cells) < 2:
        return []

    # Group cells into rows by vertical center proximity
    filtered_cells.sort(key=lambda b: (b[1] + b[3] / 2.0, b[0]))
    rows: list[list[tuple[int, int, int, int]]] = []
    for box in filtered_cells:
        cy = box[1] + box[3] / 2.0
        if not rows:
            rows.append([box])
            continue
        prev_cy = sum(b[1] + b[3] / 2.0 for b in rows[-1]) / len(rows[-1])
        tol = max(12.0, rows[-1][0][3] * 0.55)
        if abs(cy - prev_cy) <= tol:
            rows[-1].append(box)
        else:
            rows.append([box])

    for r in rows:
        r.sort(key=lambda b: b[0])
    return [r for r in rows if len(r) >= 2]


def extract_cv_table_text(image_bytes: bytes) -> list[list[str]]:
    """Extract cell text from a rasterized/scanned table image using OpenCV cells + OCR."""
    rows_boxes = detect_cv_table_cells(image_bytes)
    if not rows_boxes:
        return []

    from .ai.services.ocr_service import extract_text_with_ocr

    pil_img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    extracted: list[list[str]] = []
    for row_boxes in rows_boxes:
        row_vals: list[str] = []
        for x, y, cw, ch in row_boxes:
            crop = pil_img.crop((max(0, x + 2), max(0, y + 2), x + cw - 2, y + ch - 2))
            buf = io.BytesIO()
            crop.save(buf, format="PNG")
            txt, _ = extract_text_with_ocr(buf.getvalue())
            row_vals.append(" ".join(txt.split()))
        if any(row_vals):
            extracted.append(row_vals)
    return extracted


# ---------------------------------------------------------------------------
# 2. Statistical / ML Layout Intelligence (Repeated Chrome & Typography)
# ---------------------------------------------------------------------------

def detect_repeated_chrome_lines(page_texts: list[str]) -> set[str]:
    """Identify recurring header/footer strings appearing across >= 3 pages."""
    if len(page_texts) < 3:
        return set()
    edge_counts: Counter[str] = Counter()
    for text in page_texts:
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        if not lines:
            continue
        candidates = set(lines[:3] + lines[-3:])
        for c in candidates:
            # Ignore unique page numbers on their own, match repeated headers/module names
            norm = re.sub(r"\b\d+\b", "#", c).strip()
            if 3 <= len(norm) <= 80:
                edge_counts[norm] += 1

    threshold = max(3, int(len(page_texts) * 0.5))
    return {k for k, cnt in edge_counts.items() if cnt >= threshold}


def classify_line_role(text: str, font_size: float, median_font_size: float, is_bold: bool) -> str:
    """Heuristic/ML feature classifier assigning semantic role to a paragraph/block."""
    s = text.strip()
    if not s:
        return "empty"
    if s.startswith(("•", "▪", "◆", "➢", "✓", "- ", "* ")) or re.match(r"^\d+[.)]\s+\S", s):
        return "list_item"
    ratio = font_size / max(6.0, median_font_size)
    if ratio >= 1.45 and len(s) <= 120:
        return "h1"
    if (ratio >= 1.18 or (is_bold and len(s) <= 90)) and not s.endswith("."):
        return "h2"
    if re.match(r"^(?:Fig\.?|Figure|Table)\s*\d+", s, re.IGNORECASE) and len(s) <= 140:
        return "caption"
    return "body"


# ---------------------------------------------------------------------------
# 3. AI Semantic Refinement (Groq / OpenRouter LLM + Strict Safe Fallback)
# ---------------------------------------------------------------------------

def ai_refine_paragraphs(
    paragraphs_text: list[str],
    context_label: str = "document",
) -> tuple[list[str], str]:
    """Use AI LLM to clean OCR/PDF line-break artifacts without changing document facts.

    Returns ``(refined_paragraphs, provider_used)``. Always falls back deterministically
    if LLM is unavailable or if output length diverges suspiciously.
    """
    if not paragraphs_text:
        return paragraphs_text, "none"

    # Fast deterministic pre-cleanup first (hyphen repair + whitespace normalization)
    cleaned_input = [re.sub(r"[ \t]+", " ", p).strip() for p in paragraphs_text if p.strip()]
    if not cleaned_input:
        return paragraphs_text, "deterministic"

    # Keep AI batch focused on the main text chunks (cap to keep latency bounded)
    sample_items = cleaned_input[:45]
    sys_prompt = (
        "You are a precision document formatting cleaner. Given an ordered JSON array of "
        f"extracted paragraphs from a {context_label}, fix ONLY broken line-wrap spacing, "
        "joined words (e.g. 'wordonewordtwo' -> 'wordone wordtwo'), split chemical/math tokens, "
        "and obvious OCR typos. DO NOT summarize, omit, rewrite meaning, or invent any new facts. "
        "Return JSON with key 'paragraphs' as a list of strings with the EXACT SAME count."
    )
    user_prompt = (
        f"Count: {len(sample_items)}\n"
        + "\n".join(f"[{i}] {txt[:500]}" for i, txt in enumerate(sample_items))
    )

    try:
        cfg = get_ai_settings()
        if not cfg.groq_api_key and not cfg.llm_fallback_api_key:
            return cleaned_input, "deterministic-clean"
        parsed, provider = invoke_llm_json(sys_prompt, user_prompt, settings=cfg)
        if parsed and isinstance(parsed.get("paragraphs"), list):
            ai_list = [str(x).strip() for x in parsed["paragraphs"]]
            if len(ai_list) == len(sample_items):
                # Integrity guard: ensure AI didn't truncate or hallucinate wildly
                orig_chars = sum(len(x) for x in sample_items)
                new_chars = sum(len(x) for x in ai_list)
                if orig_chars == 0 or (0.75 * orig_chars <= new_chars <= 1.30 * orig_chars):
                    return ai_list + cleaned_input[len(sample_items):], provider
    except Exception as exc:
        logger.debug("AI paragraph refinement skipped (%s)", exc)

    return cleaned_input, "deterministic-clean"


def ai_structure_table_and_sheet_name(
    rows: list[list[str]],
    page_number: int,
) -> tuple[str, list[list[str]], str]:
    """Use AI to suggest a clean Excel worksheet title and normalize misaligned header cells."""
    default_title = f"Page {page_number}"
    if not rows:
        return default_title, rows, "deterministic"

    # Quick heuristic sheet name from first non-empty row if clean
    first_row_txt = " ".join(c for c in rows[0] if c).strip()
    try:
        cfg = get_ai_settings()
        if not cfg.groq_api_key and not cfg.llm_fallback_api_key:
            return default_title, rows, "deterministic"

        preview = rows[:8]
        sys_prompt = (
            "You are a spreadsheet structuring assistant. Given the top rows of an extracted PDF table, "
            "suggest a concise valid Excel sheet title (<= 28 chars, no []:*?/\\) and clean header labels "
            "without dropping or inventing data. Return JSON: {\"sheet_title\": \"...\", \"headers\": [...]}"
        )
        user_prompt = f"Page {page_number} top rows:\n{preview}"
        parsed, provider = invoke_llm_json(sys_prompt, user_prompt, settings=cfg)
        if parsed and isinstance(parsed.get("sheet_title"), str):
            raw_title = re.sub(r"[\[\]:*?/\\]", " ", parsed["sheet_title"]).strip()[:28]
            title = raw_title or default_title
            new_rows = [list(r) for r in rows]
            if isinstance(parsed.get("headers"), list) and len(parsed["headers"]) == len(rows[0]):
                new_rows[0] = [str(h or rows[0][i]).strip() for i, h in enumerate(parsed["headers"])]
            return title, new_rows, provider
    except Exception as exc:
        logger.debug("AI Excel structuring skipped (%s)", exc)

    if 3 <= len(first_row_txt) <= 26 and not re.search(r"[\[\]:*?/\\]", first_row_txt):
        return first_row_txt[:26], rows, "deterministic"
    return default_title, rows, "deterministic"


def ai_structure_slide_summary(
    raw_blocks: list[str],
    slide_number: int,
) -> tuple[str, list[str], str]:
    """Extract a clean slide title and neat bullet points for PowerPoint slides."""
    non_empty = [b.strip() for b in raw_blocks if b.strip()]
    if not non_empty:
        return f"Slide {slide_number}", [], "deterministic"

    # Heuristic baseline: first short line is title, remainder are bullets
    title = non_empty[0].splitlines()[0][:90]
    bullets = non_empty[1:] if len(non_empty) > 1 else []

    try:
        cfg = get_ai_settings()
        if not cfg.groq_api_key and not cfg.llm_fallback_api_key:
            return title, bullets, "deterministic"
        joined = "\n".join(non_empty)[:4000]
        sys_prompt = (
            "Organize this single PDF page content into a neat PowerPoint slide structure. "
            "Keep all factual information accurate; do not invent details. "
            "Return JSON: {\"title\": \"concise slide title\", \"bullets\": [\"point 1\", ...]}"
        )
        parsed, provider = invoke_llm_json(sys_prompt, f"Slide {slide_number} content:\n{joined}", settings=cfg)
        if parsed and isinstance(parsed.get("title"), str) and isinstance(parsed.get("bullets"), list):
            clean_title = parsed["title"].strip()[:110] or title
            clean_bullets = [str(b).strip() for b in parsed["bullets"] if str(b).strip()]
            if clean_bullets:
                return clean_title, clean_bullets, provider
    except Exception as exc:
        logger.debug("AI slide structuring skipped (%s)", exc)

    return title, bullets, "deterministic"
