import io

import pymupdf as fitz
from docx import Document
from openpyxl import load_workbook
from PIL import Image
from pptx import Presentation

from fastapi.testclient import TestClient

from app.advanced_ops import (
    edit,
    images_to_pdf,
    inspect_pdf,
    page_numbers,
    pdf_to_docx,
    pdf_to_jpg,
    pdf_to_pptx,
    pdf_to_xlsx,
    protect,
    redact,
    unlock,
    watermark,
)
from app.main import app


def sample_pdf() -> bytes:
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), "Hello cloud PDF")
    data = document.tobytes()
    document.close()
    return data


def test_office_and_image_conversions():
    data = sample_pdf()
    docx = Document(io.BytesIO(pdf_to_docx(data).content))
    assert "Hello cloud PDF" in docx.paragraphs[0].text
    assert load_workbook(io.BytesIO(pdf_to_xlsx(data).content)).worksheets
    assert len(Presentation(io.BytesIO(pdf_to_pptx(data).content)).slides) == 1

    image = io.BytesIO()
    Image.new("RGB", (80, 80), "white").save(image, "PNG")
    converted = fitz.open(stream=images_to_pdf([("test.png", image.getvalue())]).content, filetype="pdf")
    assert len(converted) == 1
    converted.close()


def test_render_edit_redact_and_protection():
    data = sample_pdf()
    assert len(pdf_to_jpg(data)) == 1
    edited = edit(data, [{"type": "text", "page": 1, "x": 72, "y": 120, "value": "Edited"}]).content
    assert "Edited" in fitz.open(stream=edited, filetype="pdf")[0].get_text()
    redacted = redact(data, [{"page": 1, "x": 60, "y": 55, "width": 150, "height": 30}]).content
    assert len(fitz.open(stream=redacted, filetype="pdf")) == 1

    secured = protect(data, "secret").content
    unlocked = unlock(secured, "secret").content
    document = fitz.open(stream=unlocked, filetype="pdf")
    assert not document.needs_pass
    document.close()


def test_inspect_page_numbers_watermark_and_shapes():
    doc = fitz.open()
    for i in range(1, 4):
        p = doc.new_page()
        p.insert_text((72, 72), f"Page body {i}")
    data = doc.tobytes()
    doc.close()

    info = inspect_pdf(data)
    assert info["page_count"] == 3
    assert info["encrypted"] is False
    assert len(info["thumbnails"]) == 3

    enc_info = inspect_pdf(protect(data, "pw123").content)
    assert enc_info["encrypted"] is True

    numbered = page_numbers(data, start=1, position="bottom-right", number_format="page_x_of_y", skip_first=True).content
    ndoc = fitz.open(stream=numbered, filetype="pdf")
    assert "Page 1 of 3" not in ndoc[0].get_text()
    assert "Page 1 of 3" in ndoc[1].get_text()
    assert "Page 2 of 3" in ndoc[2].get_text()
    ndoc.close()

    wm = watermark(data, "CONFIDENTIAL", opacity=0.3, rotation=45, position="center", page_ranges="1-2").content
    wdoc = fitz.open(stream=wm, filetype="pdf")
    assert "CONFIDENTIAL" in wdoc[0].get_text()
    assert "CONFIDENTIAL" not in wdoc[2].get_text()
    wdoc.close()

    edited = edit(
        data,
        [
            {"type": "text", "page": 1, "x": 72, "y": 140, "value": "Added Note", "bold": True},
            {"type": "circle", "page": 1, "x": 50, "y": 50, "x2": 120, "y2": 120, "color": "#2563eb"},
            {"type": "freehand", "page": 1, "points": [[10, 10], [20, 20], [30, 15]], "color": "#dc2626"},
        ],
        page_order=[1, 0, 2],  # Insert blank page between 1 and 2
    ).content
    edoc = fitz.open(stream=edited, filetype="pdf")
    assert len(edoc) == 3
    assert "Added Note" in edoc[0].get_text()
    assert edoc[1].get_text().strip() == ""
    edoc.close()


def test_png_and_inspect_api_endpoints():
    data = sample_pdf()
    pngs = pdf_to_jpg(data, dpi=72, image_format="png")
    assert pngs[0].filename.endswith(".png")
    assert pngs[0].media_type == "image/png"

    client = TestClient(app)
    res = client.post("/api/v1/tools/inspect", files={"file": ("sample.pdf", data, "application/pdf")})
    assert res.status_code == 200
    assert res.json()["page_count"] == 1

    job_res = client.post(
        "/api/v1/tools/page-numbers/jobs",
        files={"files": ("sample.pdf", data, "application/pdf")},
        data={"number_format": "01", "number_position": "top-right"},
    )
    assert job_res.status_code == 202
    job_id = job_res.json()["id"]
    status = client.get(f"/api/v1/jobs/{job_id}").json()
    assert status["original_bytes"] == len(data)


def test_pdf_to_docx_bakes_annotated_raster_diagram():
    import io
    from PIL import Image
    from app.pdf_to_docx_advanced import _detect_diagram_regions, convert_pdf_to_docx_advanced

    img = Image.new("RGB", (180, 120), (220, 240, 255))
    img_buf = io.BytesIO()
    img.save(img_buf, format="PNG")

    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    page.insert_image(fitz.Rect(180, 220, 360, 340), stream=img_buf.getvalue())
    page.insert_text((130, 260), "Chloroplast")
    page.insert_text((140, 420), "This full body prose sentence explains photosynthesis across the leaf cross-section.")
    pdf_bytes = doc.tobytes()

    regions = _detect_diagram_regions(doc[0])
    doc.close()
    assert len(regions) == 1
    rect, labels = regions[0]
    assert rect.x0 < 175 and len(labels) == 1

    res, stats = convert_pdf_to_docx_advanced(pdf_bytes, ai_enhance=False)
    assert stats.diagrams_preserved >= 1
    assert res.filename == "converted.docx"


def test_pdf_to_docx_repairs_table_gridcol_and_inline_spacing():
    import io
    from PIL import Image
    from docx import Document
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Inches
    from app.pdf_to_docx_advanced import ConversionStats, _postprocess_docx

    img = Image.new("RGB", (120, 80), (255, 200, 220))
    img_buf = io.BytesIO()
    img.save(img_buf, format="PNG")

    doc = Document()
    tbl = doc.add_table(rows=1, cols=2)
    cols = tbl._tbl.tblGrid.findall(qn("w:gridCol"))
    cols[0].set(qn("w:w"), "5060")
    cols[1].set(qn("w:w"), "5060")
    for idx, target_w in enumerate(("1500", "6000")):
        tc_pr = tbl.rows[0].cells[idx]._tc.get_or_add_tcPr()
        tc_w = tc_pr.find(qn("w:tcW"))
        if tc_w is None:
            tc_w = OxmlElement("w:tcW")
            tc_pr.append(tc_w)
        tc_w.set(qn("w:type"), "dxa")
        tc_w.set(qn("w:w"), target_w)

    p = doc.add_paragraph()
    p.add_run().add_picture(io.BytesIO(img_buf.getvalue()), width=Inches(1.5))
    p_pr = p._p.get_or_add_pPr()
    sp = OxmlElement("w:spacing")
    sp.set(qn("w:line"), "200")
    sp.set(qn("w:lineRule"), "exact")
    p_pr.append(sp)

    buf = io.BytesIO()
    doc.save(buf)
    stats = ConversionStats()
    repaired_bytes = _postprocess_docx(buf.getvalue(), script_hints=[], stats=stats, ai_enhance=False)

    repaired = Document(io.BytesIO(repaired_bytes))
    repaired_cols = [c.get(qn("w:w")) for c in repaired.tables[0]._tbl.tblGrid.findall(qn("w:gridCol"))]
    assert repaired_cols == ["1500", "6000"]
    inl_p = next(par for par in repaired.paragraphs if par._p.xpath(".//wp:inline"))
    inl_sp = inl_p._p.find(qn("w:pPr")).find(qn("w:spacing"))
    assert inl_sp.get(qn("w:lineRule")) == "auto"
    assert int(inl_sp.get(qn("w:line"))) >= 240
