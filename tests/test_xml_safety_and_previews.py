from __future__ import annotations

import io
import pathlib
import zipfile

import pymupdf as fitz
import pytest
from docx import Document
from fastapi.testclient import TestClient

from app.conversions_advanced import pdf_to_pptx_advanced, pdf_to_xlsx_advanced
from app.main import app
from app.pdf_to_docx_advanced import convert_pdf_to_docx_advanced
from app.validation import sanitize_sheet_title, sanitize_xml_text


def test_sanitize_xml_text_and_sheet_title():
    dirty = "Hello\x00World\x07!\x0bLine\x0cBreak\x1fEnd\tOK\nNext\r\nनमस्ते • C₃\ufffe\uffff"
    cleaned = sanitize_xml_text(dirty)
    assert "\x00" not in cleaned
    assert "\x07" not in cleaned
    assert "\x0b" not in cleaned
    assert "\x0c" not in cleaned
    assert "\x1f" not in cleaned
    assert "\ufffe" not in cleaned
    assert "\uffff" not in cleaned
    assert "HelloWorld!LineBreakEnd\tOK\nNext\r\nनमस्ते • C₃" == cleaned

    # Lone surrogate stripped cleanly
    assert sanitize_xml_text("ab\ud800cd") == "abcd"
    assert sanitize_xml_text(None) == ""

    # Sheet title removes forbidden Excel chars & truncates <= 31 chars
    st = sanitize_sheet_title("Sales/2026: [Q1]*?Very Long Sheet Title Here\x00")
    assert len(st) <= 31
    for ch in ("/", "\\", "?", "*", "[", "]", ":", "\x00"):
        assert ch not in st


def _pdf_with_control_chars() -> bytes:
    """Build a synthetic PDF containing NULL bytes & control characters in text and a table."""
    doc = fitz.open()
    pg = doc.new_page(width=595, height=842)
    pg.insert_text((50, 60), "Report\x00 Title\x07 Here", fontsize=15)
    pg.insert_text((50, 100), "Body\x0b with\x0c invalid\x1f XML control chars.", fontsize=11)

    # Bordered table with control chars
    pg.draw_rect(fitz.Rect(50, 140, 480, 220), color=(0, 0, 0), width=1)
    pg.draw_line((50, 180), (480, 180), color=(0, 0, 0), width=1)
    pg.draw_line((240, 140), (240, 220), color=(0, 0, 0), width=1)
    pg.insert_text((60, 165), "Col\x00 A", fontsize=10)
    pg.insert_text((250, 165), "Col\x08 B", fontsize=10)
    pg.insert_text((60, 205), "Val\x0e 1", fontsize=10)
    pg.insert_text((250, 205), "Val\x1f 2", fontsize=10)

    out = doc.tobytes()
    doc.close()
    return out


def _empty_pdf() -> bytes:
    doc = fitz.open()
    doc.new_page(width=595, height=842)
    out = doc.tobytes()
    doc.close()
    return out


def _mixed_orientation_pdf() -> bytes:
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((50, 80), "Portrait Page 1", fontsize=14)
    p2 = doc.new_page(width=842, height=595)
    p2.insert_text((50, 80), "Landscape Page 2", fontsize=14)
    out = doc.tobytes()
    doc.close()
    return out


@pytest.mark.parametrize("mode", ["advanced", "editable", "visual", "visual_replica", "ocr"])
def test_pdf_to_docx_all_modes_handle_control_chars(mode: str):
    pdf_bytes = _pdf_with_control_chars()
    res, stats = convert_pdf_to_docx_advanced(pdf_bytes, mode=mode, ai_enhance=False, roundtrip_qa=False)
    assert res.content and len(res.content) > 2000
    assert stats.pages_converted == 1
    # Verify output opens cleanly as a valid DOCX ZIP
    docx = Document(io.BytesIO(res.content))
    assert docx is not None


def test_pdf_to_xlsx_and_pptx_handle_control_chars():
    pdf_bytes = _pdf_with_control_chars()
    xlsx_res = pdf_to_xlsx_advanced(pdf_bytes, ai_enhance=False)
    assert xlsx_res.content and len(xlsx_res.content) > 1000
    with zipfile.ZipFile(io.BytesIO(xlsx_res.content)) as zf:
        assert any(n.startswith("xl/worksheets/") for n in zf.namelist())

    pptx_res = pdf_to_pptx_advanced(pdf_bytes, ai_enhance=False)
    assert pptx_res.content and len(pptx_res.content) > 2000
    with zipfile.ZipFile(io.BytesIO(pptx_res.content)) as zf:
        assert any(n.startswith("ppt/slides/") for n in zf.namelist())


def test_empty_and_mixed_orientation_pdfs():
    empty_res, empty_stats = convert_pdf_to_docx_advanced(_empty_pdf(), mode="advanced", ai_enhance=False, roundtrip_qa=False)
    assert empty_res.content
    assert empty_stats.pages_converted == 1

    mix_res, mix_stats = convert_pdf_to_docx_advanced(_mixed_orientation_pdf(), mode="advanced", ai_enhance=False, roundtrip_qa=False)
    assert mix_res.content
    assert mix_stats.pages_converted == 2
    docx = Document(io.BytesIO(mix_res.content))
    assert len(docx.sections) == 2


def test_lesson_11_sidebar_qa_counts_paragraphs_inside_table():
    sample = pathlib.Path(".tmp_page1/Lesson-11-page1.pdf")
    if not sample.exists():
        pytest.skip("Lesson-11-page1.pdf not present")
    res, stats = convert_pdf_to_docx_advanced(sample.read_bytes(), mode="advanced", ai_enhance=False, roundtrip_qa=False)
    assert res.content
    assert stats.bullets_fixed == 8
    assert stats.footers_reconstructed == 1
    assert stats.quality_report["paragraph_count"] >= 10
    assert stats.quality_report["footer_count"] == 1
    assert stats.quality_report["text_recall"] >= 0.95


def _make_sample_pdf_with_image() -> bytes:
    """Create a 2-page PDF containing text and an embedded PNG image."""
    from PIL import Image

    img_buf = io.BytesIO()
    Image.new("RGB", (60, 40), color=(4, 99, 194)).save(img_buf, format="PNG")
    png_bytes = img_buf.getvalue()

    doc = fitz.open()
    p1 = doc.new_page(width=400, height=500)
    p1.insert_text((40, 60), "Preview test page one", fontsize=12)
    p1.insert_image(fitz.Rect(40, 90, 140, 160), stream=png_bytes)
    p2 = doc.new_page(width=400, height=500)
    p2.insert_text((40, 60), "Preview test page two", fontsize=12)
    out = doc.tobytes()
    doc.close()
    return out


def _run_job_and_wait(client: TestClient, tool: str, pdf_bytes: bytes, data: dict | None = None) -> dict:
    r = client.post(
        f"/api/v1/tools/{tool}/jobs",
        files={"files": ("sample.pdf", pdf_bytes, "application/pdf")},
        data=data or {},
    )
    assert r.status_code == 202, f"{tool}: {r.text}"
    jid = r.json()["id"]
    st = client.get(f"/api/v1/jobs/{jid}").json()
    assert st["status"] == "completed", f"{tool}: {st}"
    return st


def test_universal_preview_endpoint_supports_all_output_formats():
    client = TestClient(app)
    pdf_bytes = _make_sample_pdf_with_image()

    # 1. Plain PDF
    st_pdf = _run_job_and_wait(client, "compress", pdf_bytes)
    p_pdf = client.get(f"/api/v1/jobs/{st_pdf['id']}/preview")
    assert p_pdf.status_code == 200
    assert p_pdf.json()["type"] == "pdf"
    assert p_pdf.json()["page_count"] == 2

    # 2. Encrypted PDF (without password, wrong password, right password)
    st_prot = _run_job_and_wait(client, "protect", pdf_bytes, {"password": "Secret123"})
    p_locked = client.get(f"/api/v1/jobs/{st_prot['id']}/preview").json()
    assert p_locked["type"] == "pdf_encrypted"
    assert p_locked["encrypted"] is True
    assert p_locked["wrong_password"] is False
    p_wrong = client.get(f"/api/v1/jobs/{st_prot['id']}/preview?password=nope").json()
    assert p_wrong["type"] == "pdf_encrypted"
    assert p_wrong["wrong_password"] is True
    p_unlocked = client.get(f"/api/v1/jobs/{st_prot['id']}/preview?password=Secret123").json()
    assert p_unlocked["type"] == "pdf"
    assert p_unlocked["image"].startswith("data:image/png;base64,")

    # 3. Multi-file split with index selector
    st_split = _run_job_and_wait(client, "split", pdf_bytes, {"every_page": "true"})
    assert st_split["result_count"] == 2
    p_s0 = client.get(f"/api/v1/jobs/{st_split['id']}/preview?index=0")
    p_s1 = client.get(f"/api/v1/jobs/{st_split['id']}/preview?index=1")
    assert p_s0.status_code == 200 and p_s1.status_code == 200
    assert p_s0.json()["page_count"] == 1 and p_s1.json()["page_count"] == 1

    # 4. Text (.txt)
    st_txt = _run_job_and_wait(client, "extract-text", pdf_bytes)
    p_txt = client.get(f"/api/v1/jobs/{st_txt['id']}/preview")
    assert p_txt.status_code == 200
    assert p_txt.json()["type"] == "text"
    assert "Preview test page one" in p_txt.json()["content"]

    # 5. JSON metadata (.json)
    st_meta = _run_job_and_wait(client, "metadata", pdf_bytes)
    p_meta = client.get(f"/api/v1/jobs/{st_meta['id']}/preview")
    assert p_meta.status_code == 200
    assert p_meta.json()["type"] == "json"
    assert "page_count" in p_meta.json()["content"].lower()

    # 6. ZIP archive with embedded image (extract-images)
    st_img_zip = _run_job_and_wait(client, "extract-images", pdf_bytes)
    p_zip = client.get(f"/api/v1/jobs/{st_img_zip['id']}/preview")
    assert p_zip.status_code == 200
    assert p_zip.json()["type"] == "zip"
    assert p_zip.json()["total_items"] >= 1
    assert len(p_zip.json()["images"]) >= 1

    # 7. Image (.jpg)
    st_jpg = _run_job_and_wait(client, "pdf-to-jpg", pdf_bytes, {"ranges": "1"})
    p_jpg = client.get(f"/api/v1/jobs/{st_jpg['id']}/preview")
    assert p_jpg.status_code == 200
    assert p_jpg.json()["type"] == "image"
    assert p_jpg.json()["image"].startswith("data:image/")

    # 8. DOCX, XLSX, PPTX
    st_docx = _run_job_and_wait(client, "pdf-to-word", pdf_bytes, {"ai_enhance": "false"})
    p_docx = client.get(f"/api/v1/jobs/{st_docx['id']}/preview")
    assert p_docx.status_code == 200 and p_docx.json()["type"] == "docx"

    st_xlsx = _run_job_and_wait(client, "pdf-to-excel", pdf_bytes, {"ai_enhance": "false"})
    p_xlsx = client.get(f"/api/v1/jobs/{st_xlsx['id']}/preview")
    assert p_xlsx.status_code == 200 and p_xlsx.json()["type"] == "xlsx"

    st_pptx = _run_job_and_wait(client, "pdf-to-powerpoint", pdf_bytes, {"ai_enhance": "false"})
    p_pptx = client.get(f"/api/v1/jobs/{st_pptx['id']}/preview")
    assert p_pptx.status_code == 200 and p_pptx.json()["type"] == "pptx"
