import io
from unittest.mock import patch

import cv2
import numpy as np
import pymupdf as fitz
from PIL import Image, ImageDraw

from app.advanced_ops import pdf_to_docx, pdf_to_pptx, pdf_to_xlsx
from app.ai_conversion_enhancer import (
    ai_refine_paragraphs,
    ai_structure_slide_summary,
    ai_structure_table_and_sheet_name,
    classify_line_role,
    detect_cv_table_cells,
    detect_repeated_chrome_lines,
    preprocess_image_for_ocr,
)


def _tilted_scan_bytes() -> bytes:
    img = Image.new("RGB", (400, 200), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    for y in (50, 80, 110):
        draw.rectangle([40, y, 350, y + 10], fill=(20, 20, 20))
    rotated = img.rotate(4.0, fillcolor=(255, 255, 255))
    buf = io.BytesIO()
    rotated.save(buf, format="PNG")
    return buf.getvalue()


def _raster_grid_table_bytes() -> bytes:
    img = np.full((320, 480), 255, dtype=np.uint8)
    # Draw 3x3 grid lines
    for y in (40, 120, 200, 280):
        cv2.line(img, (40, y), (440, y), 0, 2)
    for x in (40, 170, 300, 440):
        cv2.line(img, (x, 40), (x, 280), 0, 2)
    ok, enc = cv2.imencode(".png", img)
    assert ok
    return enc.tobytes()


def test_opencv_preprocess_and_table_detection():
    cleaned, skew = preprocess_image_for_ocr(_tilted_scan_bytes())
    assert len(cleaned) > 100
    assert abs(skew) >= 0.4

    rows = detect_cv_table_cells(_raster_grid_table_bytes())
    assert len(rows) == 3
    assert all(len(r) == 3 for r in rows)


def test_ml_chrome_detection_and_line_classification():
    pages = [
        "MODULE - 2\nPhotosynthesis\nBody paragraph line one\nBIOLOGY 242",
        "MODULE - 2\nPhotosynthesis\nBody paragraph line two\nBIOLOGY 243",
        "MODULE - 2\nPhotosynthesis\nBody paragraph line three\nBIOLOGY 244",
    ]
    chrome = detect_repeated_chrome_lines(pages)
    assert "MODULE - #" in chrome
    assert "BIOLOGY #" in chrome
    assert "Photosynthesis" in chrome

    assert classify_line_role("11.1 PHOTOSYNTHESIS", 16.0, 10.0, True) == "h1"
    assert classify_line_role("• Define photosynthesis", 10.0, 10.0, False) == "list_item"
    assert classify_line_role("Fig. 11.1 Structure of leaf", 9.5, 10.0, False) == "caption"


def test_ai_refinement_and_integrity_guard():
    sample = ["Green plants   utilize sunlight to synthesize carbohydrates from CO2 and H2O."]
    # 1. Mocked valid AI cleanup
    with patch(
        "app.ai_conversion_enhancer.invoke_llm_json",
        return_value=({"paragraphs": ["Green plants utilize sunlight to synthesize carbohydrates from CO2 and H2O."]}, "groq:mock"),
    ):
        out, provider = ai_refine_paragraphs(sample)
        assert out == ["Green plants utilize sunlight to synthesize carbohydrates from CO2 and H2O."]
        assert provider == "groq:mock"

    # 2. Integrity guard rejects truncated hallucinated LLM output
    with patch(
        "app.ai_conversion_enhancer.invoke_llm_json",
        return_value=({"paragraphs": ["Short"]}, "groq:mock"),
    ):
        out, provider = ai_refine_paragraphs(sample)
        assert "Green plants utilize sunlight" in out[0]
        assert provider == "deterministic-clean"


def test_ai_excel_and_slide_structuring_deterministic_fallback():
    rows = [["Module", "Score"], ["Photosynthesis", "95"]]
    title, norm_rows, _ = ai_structure_table_and_sheet_name(rows, page_number=1)
    assert len(title) <= 28
    assert norm_rows == rows

    s_title, bullets, _ = ai_structure_slide_summary(["Photosynthesis Overview", "Point one", "Point two"], 1)
    assert s_title == "Photosynthesis Overview"
    assert bullets == ["Point one", "Point two"]


def test_converters_run_cleanly_with_ai_enhance_flag():
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((60, 60), "Photosynthesis Summary")
    page.insert_text((60, 90), "Green plants convert light energy into chemical energy.")
    pdf_bytes = doc.tobytes()
    doc.close()

    with patch("app.ai_conversion_enhancer.invoke_llm_json", return_value=(None, "deterministic-fallback")):
        d_res = pdf_to_docx(pdf_bytes, ai_enhance=True)
        assert len(d_res.content) > 500
        assert d_res.metadata["ai_enhanced"] is True

        x_res = pdf_to_xlsx(pdf_bytes, ai_enhance=True)
        assert x_res.metadata["ai_enhanced"] is True

        p_res = pdf_to_pptx(pdf_bytes, ai_enhance=True)
        assert p_res.metadata["ai_enhanced"] is True


def test_file_to_pdf_ml_polish_images_office_and_html():
    from docx import Document
    from openpyxl import Workbook
    from pptx import Presentation
    from pptx.util import Inches as PptxInches

    from app.advanced_ops import html_to_pdf, images_to_pdf, office_to_pdf

    # 1. Images -> PDF with OpenCV auto-deskew & mocked searchable OCR layer
    with patch("app.ai.services.ocr_service.extract_text_with_ocr", return_value=("Deskewed Invoice Total 500", 0.95)):
        img_pdf = images_to_pdf(
            [("tilted.png", _tilted_scan_bytes())],
            ai_enhance=True,
            ocr_searchable=True,
        )
    assert img_pdf.metadata["ai_enhanced"] is True
    assert img_pdf.metadata["deskewed_images"] == 1
    assert img_pdf.metadata["searchable_pages"] == 1
    idoc = fitz.open(stream=img_pdf.content, filetype="pdf")
    try:
        assert "Deskewed Invoice" in idoc[0].get_text()
    finally:
        idoc.close()

    # 2. Word -> PDF with proportional tables & Page X of Y footer
    doc = Document()
    doc.add_heading("Project Report", level=1)
    tbl = doc.add_table(rows=2, cols=2)
    tbl.rows[0].cells[0].text = "ID"
    tbl.rows[0].cells[1].text = "Detailed Description Column"
    tbl.rows[1].cells[0].text = "1"
    tbl.rows[1].cells[1].text = "Completed cleanly"
    dbuf = io.BytesIO()
    doc.save(dbuf)
    w_pdf = office_to_pdf(dbuf.getvalue(), ".docx", ai_enhance=True)
    assert w_pdf.metadata["ai_enhanced"] is True
    wdoc = fitz.open(stream=w_pdf.content, filetype="pdf")
    try:
        assert "Page 1 of 1" in wdoc[0].get_text()
    finally:
        wdoc.close()

    # 3. Excel -> PDF with clean headers & footer
    wb = Workbook()
    ws = wb.active
    ws.append(["Code", "Item"])
    ws.append(["A1", "Sample"])
    xbuf = io.BytesIO()
    wb.save(xbuf)
    x_pdf = office_to_pdf(xbuf.getvalue(), ".xlsx", ai_enhance=True)
    assert x_pdf.metadata["ai_enhanced"] is True

    # 4. PPTX -> PDF with slide bar & counter
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[6])
    s.shapes.add_textbox(PptxInches(1), PptxInches(1), PptxInches(5), PptxInches(1)).text_frame.text = "Slide Title"
    pbuf = io.BytesIO()
    prs.save(pbuf)
    p_pdf = office_to_pdf(pbuf.getvalue(), ".pptx", ai_enhance=True)
    assert p_pdf.metadata["ai_enhanced"] is True

    # 5. HTML -> PDF strips script tags
    h_pdf = html_to_pdf(html_content="<script>alert(1)</script><h1>Clean Report</h1>", ai_enhance=True)
    hdoc = fitz.open(stream=h_pdf.content, filetype="pdf")
    try:
        txt = hdoc[0].get_text()
        assert "Clean Report" in txt
        assert "alert(1)" not in txt
    finally:
        hdoc.close()
