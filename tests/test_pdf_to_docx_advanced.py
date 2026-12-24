import io
import json
import zipfile

import pymupdf as fitz
from docx import Document
from docx.oxml.ns import qn
from fastapi.testclient import TestClient

from app.main import app
from app.pdf_to_docx_advanced import (
    ConversionStats,
    _postprocess_docx,
    convert_pdf_to_docx_advanced,
    render_docx_preview,
)


def _illustrated_textbook_pdf() -> bytes:
    """Create a realistic PDF with a vector diagram + labels, 'z' bullets, and a table."""
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)

    # Header & prose
    page.insert_text((50, 55), "11.1 PHOTOSYNTHESIS", fontsize=15)
    page.insert_text((50, 85), "Green plants synthesize carbohydrates from CO2 and H2O.", fontsize=11)

    # Simulated leaked Wingdings 'z' bullets
    page.insert_text((55, 115), "z  define photosynthesis;", fontsize=11)
    page.insert_text((55, 132), "z  explain light and dark reactions.", fontsize=11)

    # Vector diagram with curves + arrows + internal floating labels
    shape = page.new_shape()
    shape.draw_oval(fitz.Rect(110, 170, 260, 260))
    shape.draw_line((260, 215), (340, 215))
    shape.draw_line((330, 208), (340, 215))
    shape.draw_line((330, 222), (340, 215))
    shape.draw_oval(fitz.Rect(340, 170, 480, 260))
    shape.finish(color=(0.15, 0.35, 0.75), width=2)
    shape.commit()
    page.insert_text((145, 218), "PS II (P680)", fontsize=10)
    page.insert_text((365, 218), "PS I (P700)", fontsize=10)
    page.insert_text((160, 285), "Fig. 11.3 Electron transport", fontsize=10)

    # Simple 2-column comparison table
    t = page.new_shape()
    t.draw_rect(fitz.Rect(60, 320, 520, 420))
    t.draw_line((290, 320), (290, 420))
    t.draw_line((60, 350), (520, 350))
    t.finish(color=(0.2, 0.2, 0.2), width=1)
    t.commit()
    page.insert_text((75, 340), "Photosystem I", fontsize=10)
    page.insert_text((305, 340), "Photosystem II", fontsize=10)
    page.insert_text((75, 375), "Reaction centre P700", fontsize=10)
    page.insert_text((305, 375), "Reaction centre P680", fontsize=10)

    data = doc.tobytes()
    doc.close()
    return data


def test_advanced_pdf_to_docx_preserves_diagrams_fixes_bullets_and_renders_preview():
    pdf_bytes = _illustrated_textbook_pdf()
    result, stats = convert_pdf_to_docx_advanced(pdf_bytes, mode="advanced")

    assert stats.pages_converted == 1
    assert stats.diagrams_preserved >= 1
    assert stats.bullets_fixed >= 2

    # Converted DOCX must contain at least one embedded PNG figure from the baked vector diagram
    with zipfile.ZipFile(io.BytesIO(result.content)) as zf:
        media = [n for n in zf.namelist() if n.startswith("word/media/")]
        assert len(media) >= 1

    docx_doc = Document(io.BytesIO(result.content))
    all_text = "\n".join(p.text for p in docx_doc.paragraphs) + "\n" + "\n".join(
        cell.text for tbl in docx_doc.tables for row in tbl.rows for cell in row.cells
    )
    assert "11.1 PHOTOSYNTHESIS" in all_text
    assert "• define photosynthesis;" in all_text
    assert "• explain light and dark reactions." in all_text
    # Diagram labels were baked into the figure instead of dangling as separate paragraphs
    assert "PS II (P680)" not in all_text
    assert "Fig. 11.3 Electron transport" in all_text

    # Preview HTML should include both text and embedded data-URI figure
    preview = render_docx_preview(result.content)
    assert preview["image_count"] >= 1
    assert "data:image/" in preview["html"]
    assert "11.1 PHOTOSYNTHESIS" in preview["html"]


def test_postprocess_repairs_exact_table_heights_and_blank_pages():
    doc = Document()
    doc.add_paragraph("First page text")
    doc.add_page_break()
    doc.add_page_break()  # Redundant blank page break
    tbl = doc.add_table(rows=1, cols=2)
    tbl.rows[0].cells[0].text = "z  Bullet inside cell"
    tbl.rows[0].cells[1].text = "Wrapped text"

    # Force exact row height like pdf2docx does
    from docx.oxml import OxmlElement

    tr_pr = tbl.rows[0]._tr.get_or_add_trPr()
    tr_h = OxmlElement("w:trHeight")
    tr_h.set(qn("w:val"), "300")
    tr_h.set(qn("w:hRule"), "exact")
    tr_pr.append(tr_h)

    buf = io.BytesIO()
    doc.save(buf)

    stats = ConversionStats()
    repaired_bytes = _postprocess_docx(buf.getvalue(), script_hints=[], stats=stats)
    repaired = Document(io.BytesIO(repaired_bytes))

    assert stats.bullets_fixed >= 1
    assert stats.blank_pages_removed >= 1
    assert stats.tables_repaired == 1
    assert "• Bullet inside cell" in repaired.tables[0].rows[0].cells[0].text
    repaired_h = repaired.tables[0].rows[0]._tr.find(qn("w:trPr")).find(qn("w:trHeight"))
    assert repaired_h.get(qn("w:hRule")) == "atLeast"


def test_edit_preview_and_job_preview_endpoints():
    doc = fitz.open()
    page = doc.new_page(width=400, height=600)
    page.insert_text((40, 60), "Original PDF text")
    pdf_bytes = doc.tobytes()
    doc.close()

    client = TestClient(app)

    # 1. Edit live Before/After preview endpoint
    actions = json.dumps([{"type": "text", "page": 1, "x": 50, "y": 140, "value": "Previewed Edit"}])
    prev_res = client.post(
        "/api/v1/tools/edit/preview",
        files={"file": ("sample.pdf", pdf_bytes, "application/pdf")},
        data={"page": "1", "dpi": "100", "actions": actions, "rotations": json.dumps({"0": 90})},
    )
    assert prev_res.status_code == 200
    body = prev_res.json()
    assert body["page"] == 1
    assert body["width"] == 600.0  # Rotated 90 deg swaps 400x600 -> 600x400
    assert body["height"] == 400.0
    assert body["edited_image"].startswith("data:image/png;base64,")
    assert body["original_image"].startswith("data:image/png;base64,")

    # 2. PDF-to-Word job + /preview endpoint + conversion metadata
    job_res = client.post(
        "/api/v1/tools/pdf-to-word/jobs",
        files={"files": ("textbook.pdf", _illustrated_textbook_pdf(), "application/pdf")},
        data={"conversion_mode": "advanced", "preserve_diagrams": "true"},
    )
    assert job_res.status_code == 202
    job_id = job_res.json()["id"]
    status = client.get(f"/api/v1/jobs/{job_id}").json()
    assert status["status"] == "completed"
    assert status["metadata"]["diagrams_preserved"] >= 1

    docx_prev = client.get(f"/api/v1/jobs/{job_id}/preview")
    assert docx_prev.status_code == 200
    assert "html" in docx_prev.json()
    assert docx_prev.json()["image_count"] >= 1


def _multi_page_chrome_pdf() -> bytes:
    """Create a 4-page PDF with alternating headers, footers, sequential page numbers starting at 242, headings, lists & 1 real table."""
    doc = fitz.open()
    for idx in range(4):
        page = doc.new_page(width=612, height=792)
        pnum = 242 + idx
        if idx % 2 == 0:
            page.insert_text((40, 42), "MODULE - 2", fontsize=9)
            page.insert_text((470, 42), "Photosynthesis", fontsize=9)
            page.insert_text((40, 756), f"BIOLOGY  {pnum}", fontsize=9)
        else:
            page.insert_text((40, 42), "Photosynthesis", fontsize=9)
            page.insert_text((470, 42), "MODULE - 2", fontsize=9)
            page.insert_text((40, 756), f"{pnum}  BIOLOGY", fontsize=9)

        page.insert_text((50, 110), f"{idx + 1}.1 SECTION HEADING", fontsize=15)
        page.insert_text((50, 145), "Plants convert solar energy into chemical energy using chlorophyll pigments.", fontsize=10.5)
        page.insert_text((55, 175), "z  first key objective item", fontsize=10.5)
        page.insert_text((55, 195), "z  second key objective item", fontsize=10.5)

        # Real bordered 3x2 table on page 2 only
        if idx == 1:
            trect = fitz.Rect(50, 230, 500, 320)
            page.draw_rect(trect, color=(0, 0, 0), width=1)
            page.draw_line((50, 260), (500, 260), color=(0, 0, 0), width=1)
            page.draw_line((50, 290), (500, 290), color=(0, 0, 0), width=1)
            page.draw_line((260, 230), (260, 320), color=(0, 0, 0), width=1)
            page.insert_text((60, 250), "Stage", fontsize=10)
            page.insert_text((270, 250), "Site", fontsize=10)
            page.insert_text((60, 280), "Light Reaction", fontsize=10)
            page.insert_text((270, 280), "Thylakoid", fontsize=10)
            page.insert_text((60, 310), "Dark Reaction", fontsize=10)
            page.insert_text((270, 310), "Stroma", fontsize=10)

    out = doc.tobytes()
    doc.close()
    return out


def test_pdf_to_docx_headers_footers_page_numbers_styles_and_modes():
    pdf_bytes = _multi_page_chrome_pdf()

    for mode in ("advanced", "editable", "visual"):
        res, stats = convert_pdf_to_docx_advanced(pdf_bytes, mode=mode, ai_enhance=False, roundtrip_qa=True)
        assert res.content and len(res.content) > 5000
        qa = stats.quality_report
        assert qa["source_pages"] == 4
        assert qa["text_recall"] >= 0.85, f"{mode}: low recall {qa['text_recall']}"
        assert qa["duplicate_warning"] is False, f"{mode}: unexpected duplicate warning"
        assert qa["header_count"] >= 1, f"{mode}: missing headers"
        assert qa["footer_count"] >= 1, f"{mode}: missing footers"
        assert qa["page_number_fields"] >= 1, f"{mode}: missing PAGE fields"
        assert stats.page_number_start == 242, f"{mode}: wrong start page {stats.page_number_start}"
        assert len(stats.page_classifications) == 4

        doc = Document(io.BytesIO(res.content))
        style_names = {p.style.name for p in doc.paragraphs if p.style and p.text.strip()}
        assert style_names - {"Normal"}, f"{mode}: expected semantic styles beyond Normal, got {style_names}"
        assert qa["quality_score"] >= 75

        # Ensure editable & smart-hybrid don't spam layout tables (only 1 genuine table exists!)
        if mode in ("advanced", "editable"):
            assert len(doc.tables) <= 3, f"{mode}: too many tables ({len(doc.tables)})"

        # Check OOXML zip opens cleanly and contains header/footer parts
        with zipfile.ZipFile(io.BytesIO(res.content)) as zf:
            names = zf.namelist()
            assert any(n.startswith("word/header") for n in names)
            assert any(n.startswith("word/footer") for n in names)


def test_pdf_to_docx_visual_replica_and_styled_editable_colors():
    doc = fitz.open()
    for idx in range(2):
        page = doc.new_page(width=612, height=792)
        # Magenta banner box with white heading text
        shape = page.new_shape()
        shape.draw_rect(fitz.Rect(48, 80, 320, 106))
        shape.finish(color=(0.84, 0.0, 0.50), fill=(0.84, 0.0, 0.50))
        shape.draw_rect(fitz.Rect(48, 125, 520, 175))
        shape.finish(color=(0.55, 0.1, 0.35), fill=(0.98, 0.92, 0.95))
        shape.commit()
        page.insert_text((56, 98), f"11.{idx + 1} PHOTOSYNTHESIS", fontsize=13, color=(1, 1, 1))
        page.insert_text((58, 152), "Important highlighted note inside shaded pink callout box.", fontsize=10.5, color=(0.1, 0.1, 0.1))
    pdf_bytes = doc.tobytes()
    doc.close()

    # Option 1: Styled Editable Word
    ed_res, ed_stats = convert_pdf_to_docx_advanced(pdf_bytes, mode="advanced", ai_enhance=False, roundtrip_qa=False)
    assert ed_stats.engine_used == "styled-editable-word"
    with zipfile.ZipFile(io.BytesIO(ed_res.content)) as zf:
        doc_xml = zf.read("word/document.xml").decode("utf-8", "ignore")
        assert "w:shd" in doc_xml, "Expected colored shading XML on heading/callout in Editable Word mode"

    # Option 2: Exact Visual Replica DOCX
    vr_res, vr_stats = convert_pdf_to_docx_advanced(pdf_bytes, mode="visual_replica", ai_enhance=False, roundtrip_qa=False)
    assert vr_stats.engine_used == "exact-visual-replica"
    assert vr_stats.image_based_pages == [1, 2]
    vr_doc = Document(io.BytesIO(vr_res.content))
    assert len(vr_doc.sections) == 2
    with zipfile.ZipFile(io.BytesIO(vr_res.content)) as zf:
        media = [n for n in zf.namelist() if n.startswith("word/media/")]
        assert len(media) == 2
