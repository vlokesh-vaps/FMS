import io
import zipfile
from pathlib import Path

import pymupdf as fitz
from docx import Document
from docx.shared import Inches
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from PIL import Image
from pptx import Presentation
from pptx.util import Inches as PptxInches

from app.advanced_ops import office_to_pdf, pdf_to_pptx, pdf_to_xlsx
from app.config import Settings
from app.conversions_advanced import render_pptx_preview, render_xlsx_preview
from app.main import app
from app.monitoring import ProjectMonitor


def _sample_png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (60, 40), (30, 120, 220)).save(buf, format="PNG")
    return buf.getvalue()


def test_word_to_pdf_preserves_headings_tables_and_images():
    doc = Document()
    doc.add_heading("Annual Biology Report", level=1)
    doc.add_paragraph("Chloroplasts convert solar energy into chemical energy.")
    doc.add_picture(io.BytesIO(_sample_png_bytes()), width=Inches(1.5))
    tbl = doc.add_table(rows=2, cols=2)
    tbl.rows[0].cells[0].text = "Stage"
    tbl.rows[0].cells[1].text = "Location"
    tbl.rows[1].cells[0].text = "Light Reaction"
    tbl.rows[1].cells[1].text = "Thylakoid"

    buf = io.BytesIO()
    doc.save(buf)

    res = office_to_pdf(buf.getvalue(), ".docx")
    pdf = fitz.open(stream=res.content, filetype="pdf")
    try:
        text = pdf[0].get_text()
        assert "Annual Biology Report" in text
        assert "Light Reaction" in text
        assert "Thylakoid" in text
        assert len(pdf[0].get_images()) >= 1
    finally:
        pdf.close()


def test_excel_to_pdf_and_pdf_to_excel_roundtrip():
    wb = Workbook()
    ws = wb.active
    ws.title = "Metrics"
    ws.append(["Module", "Score", "Status"])
    ws.append(["Photosynthesis", 95, "Pass"])
    ws.append(["Respiration", 88, "Pass"])
    xbuf = io.BytesIO()
    wb.save(xbuf)

    pdf_res = office_to_pdf(xbuf.getvalue(), ".xlsx", fit_columns=True)
    pdf_doc = fitz.open(stream=pdf_res.content, filetype="pdf")
    try:
        assert "Photosynthesis" in pdf_doc[0].get_text()
    finally:
        pdf_doc.close()

    # Now convert that PDF back into Excel and check numeric parsing + preview
    xlsx_res = pdf_to_xlsx(pdf_res.content, merge_sheets=False)
    out_wb = load_workbook(io.BytesIO(xlsx_res.content), data_only=True)
    assert len(out_wb.worksheets) >= 1
    preview = render_xlsx_preview(xlsx_res.content)
    assert preview["sheet_count"] >= 1
    flat = " ".join(cell for row in preview["sheets"][0]["rows"] for cell in row)
    assert "Photosynthesis" in flat


def test_pptx_to_pdf_and_pdf_to_pptx_hybrid():
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    tb = slide.shapes.add_textbox(PptxInches(1), PptxInches(0.5), PptxInches(6), PptxInches(1))
    tb.text_frame.text = "Module 2: Photosynthesis"
    slide.shapes.add_picture(io.BytesIO(_sample_png_bytes()), PptxInches(1), PptxInches(2), width=PptxInches(2))
    tbl_shape = slide.shapes.add_table(2, 2, PptxInches(4), PptxInches(2), PptxInches(4), PptxInches(1.5))
    tbl_shape.table.cell(0, 0).text = "Pigment"
    tbl_shape.table.cell(0, 1).text = "Peak"
    tbl_shape.table.cell(1, 0).text = "Chl-a"
    tbl_shape.table.cell(1, 1).text = "680/700 nm"
    pbuf = io.BytesIO()
    prs.save(pbuf)

    pdf_res = office_to_pdf(pbuf.getvalue(), ".pptx")
    pdf_doc = fitz.open(stream=pdf_res.content, filetype="pdf")
    try:
        txt = pdf_doc[0].get_text()
        assert "Module 2: Photosynthesis" in txt
        assert "Chl-a" in txt
        assert len(pdf_doc[0].get_images()) >= 1
    finally:
        pdf_doc.close()

    # Convert PDF -> PPTX in Smart Hybrid mode
    pptx_res = pdf_to_pptx(pdf_res.content, mode="hybrid")
    assert pptx_res.metadata["slides_created"] == 1
    assert pptx_res.metadata["editable_text_boxes"] >= 1
    prev = render_pptx_preview(pptx_res.content)
    assert prev["slide_count"] == 1
    assert any("Module 2" in t for t in prev["slides"][0]["texts"])


def test_encrypted_monitor_logs_and_password_endpoints(tmp_path: Path):
    logs_dir = tmp_path / "logs"
    cfg = Settings(
        data_dir=tmp_path / "data",
        logs_dir=logs_dir,
        monitor_password="StrongSecretPassword!1",
        monitor_signing_secret="test-monitor-signing-secret-xyz",
    )
    mon = ProjectMonitor(settings=cfg)
    mon.record("pdf_tool", "pdf-to-word", "completed", duration_ms=42.5, input_bytes=1200, output_bytes=2400)

    # Vault file on disk must be encrypted (plaintext action must NOT appear raw inside secure_vault.enc)
    vault_raw = (logs_dir / "secure_vault.enc").read_text(encoding="utf-8")
    assert "pdf-to-word" not in vault_raw
    assert (logs_dir / "app_monitor.log").exists()
    assert (logs_dir / "events.jsonl").exists()

    ok, _ = mon.verify_password("wrong-pass", client_ip="1.2.3.4")
    assert ok is False
    ok, _ = mon.verify_password("StrongSecretPassword!1", client_ip="1.2.3.4")
    assert ok is True

    events = mon.read_events()
    assert any(e["action"] == "pdf-to-word" and e["status"] == "completed" for e in events)
    assert any(e["action"] == "monitor_unlock" and e["status"] == "denied" for e in events)

    bundle = mon.export_bundle(password_protected_only=True)
    with zipfile.ZipFile(io.BytesIO(bundle)) as zf:
        assert "logs/secure_vault.enc" in zf.namelist()
        assert "logs/events.jsonl" not in zf.namelist()


def test_monitor_api_requires_password_and_unlocks():
    client = TestClient(app)

    # Unauthenticated access is blocked
    assert client.get("/api/v1/monitor/summary").status_code == 401
    assert client.get("/api/v1/monitor/logs").status_code == 401

    # Wrong password returns 401
    bad = client.post("/api/v1/monitor/unlock", json={"password": "not-the-password"})
    assert bad.status_code == 401

    # Correct password unlocks monitor endpoints
    from app.main import settings

    good = client.post("/api/v1/monitor/unlock", json={"password": settings.monitor_password})
    assert good.status_code == 200
    token = good.json()["token"]

    sum_res = client.get("/api/v1/monitor/summary", headers={"X-Monitor-Token": token})
    assert sum_res.status_code == 200
    assert sum_res.json()["vault_encrypted"] is True

    logs_res = client.get("/api/v1/monitor/logs", headers={"X-Monitor-Token": token})
    assert logs_res.status_code == 200
    assert isinstance(logs_res.json()["events"], list)

    exp_res = client.get("/api/v1/monitor/export?vault_only=true", headers={"X-Monitor-Token": token})
    assert exp_res.status_code == 200
    assert exp_res.headers["content-type"].startswith("application/zip")


def test_html_to_pdf_pdfa_extract_images_and_batch_convert():
    from app.advanced_ops import html_to_pdf, inspect_pdf, pdf_to_jpg, pdf_to_pdfa

    # 1. HTML -> PDF (and SSRF localhost block)
    html_res = html_to_pdf(html_content="<h1>Invoice</h1><table><tr><th>Item</th><td>PDF</td></tr></table>")
    hdoc = fitz.open(stream=html_res.content, filetype="pdf")
    try:
        assert "Invoice" in hdoc[0].get_text()
    finally:
        hdoc.close()

    client = TestClient(app)
    ssrf_job = client.post(
        "/api/v1/tools/html-to-pdf/jobs",
        data={"html_url": "http://127.0.0.1:8010/"},
    )
    assert ssrf_job.status_code == 202
    ssrf_status = client.get(f"/api/v1/jobs/{ssrf_job.json()['id']}").json()
    assert ssrf_status["status"] == "failed"

    # 2. PDF -> PDF/A archival XMP + OutputIntents
    pdfa_res = pdf_to_pdfa(html_res.content, level="2b")
    assert pdfa_res.metadata["pdfa_level"] == "PDF/A-2B"
    pdoc = fitz.open(stream=pdfa_res.content, filetype="pdf")
    try:
        assert "pdfaid:part>2<" in pdoc.get_xml_metadata()
    finally:
        pdoc.close()

    # 3. Scanned PDF detection + Extract Embedded Images mode
    sdoc = fitz.open()
    spage = sdoc.new_page()
    spage.insert_image(fitz.Rect(50, 50, 250, 200), stream=_sample_png_bytes())
    scanned_pdf = sdoc.tobytes()
    sdoc.close()

    info = inspect_pdf(scanned_pdf)
    assert info["is_scanned_likely"] is True

    extracted = pdf_to_jpg(scanned_pdf, mode="extract", image_format="png")
    assert len(extracted) == 1
    assert extracted[0].media_type == "image/png"

    # 4. Batch multi-file Convert job (2 PDFs -> 2 DOCX + ZIP)
    bdoc1 = fitz.open()
    bdoc1.new_page().insert_text((60, 60), "Batch Document One")
    pdf1 = bdoc1.tobytes()
    bdoc1.close()

    bdoc2 = fitz.open()
    bdoc2.new_page().insert_text((60, 60), "Batch Document Two")
    pdf2 = bdoc2.tobytes()
    bdoc2.close()

    batch_job = client.post(
        "/api/v1/tools/pdf-to-word/jobs",
        files=[
            ("files", ("first.pdf", pdf1, "application/pdf")),
            ("files", ("second.pdf", pdf2, "application/pdf")),
        ],
    )
    assert batch_job.status_code == 202
    bstat = client.get(f"/api/v1/jobs/{batch_job.json()['id']}").json()
    assert bstat["status"] == "completed"
    assert bstat["result_count"] == 2
    assert bstat["result_names"] == ["first.docx", "second.docx"]
    zip_res = client.get(bstat["download_url"])
    assert zip_res.status_code == 200
    assert zip_res.headers["content-type"].startswith("application/zip")
