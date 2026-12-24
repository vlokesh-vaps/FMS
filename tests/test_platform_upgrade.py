from __future__ import annotations

import io
import json
import time
import zipfile
from datetime import datetime, timedelta, timezone

import fitz
import pytest
from docx import Document
from fastapi.testclient import TestClient
from openpyxl import Workbook
from PIL import Image
from pptx import Presentation

from app.config import Settings
from app.main import app, batch_manager
from app.orchestrator import validate_public_url
from app.validation import validate_pdf_constraints, verify_output_integrity


def _make_sample_pdf(text: str = "FMS Stateless Batch Conversion Test", pages: int = 1) -> bytes:
    doc = fitz.open()
    for idx in range(pages):
        page = doc.new_page()
        page.insert_text((64, 72), f"{text} - Page {idx + 1}", fontsize=14)
        rect = fitz.Rect(64, 110, 420, 170)
        page.draw_rect(rect, color=(0, 0, 0), width=1)
        page.draw_line((64, 140), (420, 140), color=(0, 0, 0), width=1)
        page.draw_line((240, 110), (240, 170), color=(0, 0, 0), width=1)
        page.insert_text((72, 130), "Item", fontsize=11)
        page.insert_text((248, 130), "Status", fontsize=11)
        page.insert_text((72, 160), "Conversion", fontsize=11)
        page.insert_text((248, 160), "OK", fontsize=11)
    out = doc.tobytes()
    doc.close()
    return out


def _make_sample_docx() -> bytes:
    doc = Document()
    doc.add_heading("FMS Word Document", level=1)
    doc.add_paragraph("Clean stateless conversion verification paragraph.")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _make_sample_xlsx() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.append(["Department", "Count", "Status"])
    ws.append(["Finance", 12, "Ready"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _make_sample_pptx() -> bytes:
    prs = Presentation()
    for i in range(1, 4):
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = f"Slide {i} Title"
        slide.placeholders[1].text = f"Bullet content for slide {i}"
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def _make_sample_png() -> bytes:
    img = Image.new("RGB", (320, 200), color=(4, 99, 194))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture
def platform_client() -> TestClient:
    with TestClient(app) as client:
        yield client


def _poll_batch_until_done(client: TestClient, batch_id: str, timeout: float = 30.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        resp = client.get(f"/api/v1/batches/{batch_id}")
        assert resp.status_code == 200
        payload = resp.json()
        if payload["status"] in {"completed", "partial", "failed", "cancelled"}:
            return payload
        time.sleep(0.1)
    raise AssertionError(f"Batch {batch_id} did not reach terminal state within {timeout}s")


def test_validation_guards_and_ssrf(platform_client: TestClient) -> None:
    # 1. PDF bytes masquerading as .docx must fail signature validation
    spoof_pdf = _make_sample_pdf()
    resp = platform_client.post(
        "/api/v1/tools/word-to-pdf/jobs",
        files=[("files", ("fake.docx", spoof_pdf, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"))],
    )
    assert resp.status_code == 400
    assert "signature" in resp.json()["detail"].lower() or "match" in resp.json()["detail"].lower()

    # 2. PDF page limit enforcement
    large_pdf = _make_sample_pdf(pages=5)
    with pytest.raises(ValueError):
        validate_pdf_constraints(large_pdf, Settings(max_pdf_pages=3), "pdf-to-word")

    # 3. SSRF blocking for localhost & cloud metadata IPs
    for bad_url in (
        "http://127.0.0.1:8000/secret",
        "http://localhost/admin",
        "http://169.254.169.254/latest/meta-data/",
        "file:///etc/passwd",
    ):
        with pytest.raises(ValueError):
            validate_public_url(bad_url)


def test_all_10_conversion_tools_produce_verified_outputs(platform_client: TestClient) -> None:
    pdf_bytes = _make_sample_pdf()
    docx_bytes = _make_sample_docx()
    xlsx_bytes = _make_sample_xlsx()
    pptx_bytes = _make_sample_pptx()
    png_bytes = _make_sample_png()

    single_jobs = [
        ("pdf-to-word", ("doc.pdf", pdf_bytes, "application/pdf"), {}),
        ("pdf-to-excel", ("table.pdf", pdf_bytes, "application/pdf"), {}),
        ("pdf-to-powerpoint", ("slides.pdf", pdf_bytes, "application/pdf"), {"pptx_mode": "hybrid"}),
        ("pdf-to-jpg", ("img.pdf", pdf_bytes, "application/pdf"), {"image_format": "png", "dpi": "72"}),
        ("images-to-pdf", ("shot.png", png_bytes, "image/png"), {"page_size": "a4"}),
        ("word-to-pdf", ("sample.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"), {}),
        ("excel-to-pdf", ("sample.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"), {}),
        ("powerpoint-to-pdf", ("sample.pptx", pptx_bytes, "application/vnd.openxmlformats-officedocument.presentationml.presentation"), {"slide_ranges": "1-2"}),
        ("html-to-pdf", ("page.html", b"<h1>Hello FMS</h1><p>Valid HTML</p>", "text/html"), {}),
        ("pdf-to-pdfa", ("archive.pdf", pdf_bytes, "application/pdf"), {"pdfa_level": "2b"}),
    ]

    for tool, file_tuple, data in single_jobs:
        resp = platform_client.post(f"/api/v1/tools/{tool}/jobs", files=[("files", file_tuple)], data=data)
        assert resp.status_code == 202, f"{tool} failed submit: {resp.text}"
        job_id = resp.json()["id"]

        st = {}
        for _ in range(120):
            st = platform_client.get(f"/api/v1/jobs/{job_id}").json()
            if st["status"] in {"completed", "failed"}:
                break
            time.sleep(0.05)

        assert st["status"] == "completed", f"{tool} failed: {st.get('error')}"
        dl = platform_client.get(st["download_url"])
        assert dl.status_code == 200 and len(dl.content) > 64
        out_name = st["result_names"][0]
        expected_stem = file_tuple[0].rsplit(".", 1)[0]
        assert out_name.startswith(f"{expected_stem}."), f"{tool} changed base filename: input={file_tuple[0]}, output={out_name}"
        verify_output_integrity(dl.content, out_name, st["result_types"][0])

        if tool == "pdf-to-pdfa":
            assert st["metadata"].get("verified") is True
            assert st["metadata"].get("pdfa_level") == "PDF/A-2B"


def test_batch_partial_isolation_zip_report_retry_and_token_security(platform_client: TestClient) -> None:
    pdf_a = _make_sample_pdf("Invoice A")
    pdf_b = _make_sample_pdf("Invoice B")
    corrupt_pdf = b"%PDF-1.4\n%%corrupted-truncated-object-stream"

    resp = platform_client.post(
        "/api/v1/batches",
        data={"tool": "pdf-to-word", "conversion_mode": "editable"},
        files=[
            ("files", ("invoice_a.pdf", pdf_a, "application/pdf")),
            ("files", ("broken.pdf", corrupt_pdf, "application/pdf")),
            ("files", ("invoice_b.pdf", pdf_b, "application/pdf")),
        ],
    )
    assert resp.status_code == 202
    batch_id = resp.json()["batch_id"]

    # Browser-refresh reconnect check via GET /api/v1/batches/{batch_id}
    final = _poll_batch_until_done(platform_client, batch_id)
    assert final["status"] == "partial"
    assert final["total_files"] == 3
    assert final["completed_files"] == 2
    assert final["failed_files"] == 1

    # ZIP should contain only the 2 valid DOCX outputs
    zip_resp = platform_client.get(final["zip_download_url"])
    assert zip_resp.status_code == 200
    with zipfile.ZipFile(io.BytesIO(zip_resp.content)) as zf:
        names = zf.namelist()
        assert len(names) == 2
        assert all(n.endswith(".docx") for n in names)

    # Signed token protection on ZIP URL
    bad_zip = platform_client.get(f"/api/v1/batches/{batch_id}/zip?dt=tampered.token")
    assert bad_zip.status_code == 403

    # CSV and JSON failure reports
    csv_rep = platform_client.get(final["report_download_url"])
    assert csv_rep.status_code == 200
    assert "broken.pdf" in csv_rep.text
    json_rep = platform_client.get(final["report_download_url"].replace("format=csv", "format=json"))
    assert json_rep.status_code == 200
    assert sum(1 for it in json_rep.json()["items"] if it["status"] == "failed") == 1

    # Execution failure isolation + targeted task Retry (attempts increment)
    two_page_pdf = _make_sample_pdf("Two Pages", pages=2)
    one_page_pdf = _make_sample_pdf("Only One Page", pages=1)
    retry_batch_resp = platform_client.post(
        "/api/v1/batches",
        data={"tool": "pdf-to-jpg", "ranges": "2", "image_format": "png", "dpi": "72"},
        files=[
            ("files", ("two_pages.pdf", two_page_pdf, "application/pdf")),
            ("files", ("one_page.pdf", one_page_pdf, "application/pdf")),
        ],
    )
    assert retry_batch_resp.status_code == 202
    rb_id = retry_batch_resp.json()["batch_id"]
    rb_final = _poll_batch_until_done(platform_client, rb_id)
    assert rb_final["status"] == "partial"
    failed_item = [it for it in rb_final["items"] if it["status"] == "failed"][0]
    assert failed_item["attempts"] == 1
    retry_resp = platform_client.post(f"/api/v1/batches/{rb_id}/retry?task_id={failed_item['task_id']}")
    assert retry_resp.status_code == 200
    retried = _poll_batch_until_done(platform_client, rb_id)
    retried_item = [it for it in retried["items"] if it["task_id"] == failed_item["task_id"]][0]
    assert retried_item["attempts"] >= 2
    assert retried["completed_files"] == 1


def test_chunked_upload_staged_batch_and_stateless_ttl_cleanup(platform_client: TestClient) -> None:
    sample_pdf = _make_sample_pdf("Chunked Upload Verification", pages=2)
    midpoint = len(sample_pdf) // 2
    chunks = [sample_pdf[:midpoint], sample_pdf[midpoint:]]

    init_res = platform_client.post(
        "/api/v1/uploads/chunks/init",
        json={
            "tool": "compress",
            "filename": "large_chunked.pdf",
            "total_size": len(sample_pdf),
            "total_chunks": 2,
        },
    )
    assert init_res.status_code == 200
    upload_id = init_res.json()["upload_id"]

    for idx, data in enumerate(chunks):
        put_res = platform_client.put(
            f"/api/v1/uploads/chunks/{upload_id}/{idx}",
            files={"chunk": (f"part{idx}", data, "application/octet-stream")},
        )
        assert put_res.status_code == 200

    comp_res = platform_client.post(f"/api/v1/uploads/chunks/{upload_id}/complete")
    assert comp_res.status_code == 200
    staged = comp_res.json()

    batch_res = platform_client.post(
        "/api/v1/batches",
        data={
            "tool": "compress",
            "quality": "recommended",
            "staged_items": json.dumps([staged]),
        },
    )
    assert batch_res.status_code == 202
    batch_id = batch_res.json()["batch_id"]
    done = _poll_batch_until_done(platform_client, batch_id)
    assert done["status"] == "completed"
    assert done["completed_files"] == 1

    # Simulate TTL expiration and verify stateless cleanup purges metadata & artifacts
    expired_iso = (datetime.now(timezone.utc) - timedelta(seconds=10)).isoformat()
    rec = batch_manager._batches.get(batch_id)
    assert rec is not None
    rec.expires_at = expired_iso
    bpath = batch_manager._batch_path(batch_id)
    if bpath.is_file():
        data_json = json.loads(bpath.read_text(encoding="utf-8"))
        data_json["expires_at"] = expired_iso
        bpath.write_text(json.dumps(data_json), encoding="utf-8")
    removed = batch_manager.cleanup_expired()
    assert removed >= 1
    assert platform_client.get(f"/api/v1/batches/{batch_id}").status_code == 404


def test_batch_concurrent_benchmark_and_queue_metrics(platform_client: TestClient) -> None:
    sample_pdf = _make_sample_pdf("Benchmark Page")
    files = [("files", (f"bench_{i}.pdf", sample_pdf, "application/pdf")) for i in range(8)]

    t0 = time.perf_counter()
    resp = platform_client.post(
        "/api/v1/batches",
        data={"tool": "pdf-to-pdfa", "pdfa_level": "2b"},
        files=files,
    )
    assert resp.status_code == 202
    batch_id = resp.json()["batch_id"]
    final = _poll_batch_until_done(platform_client, batch_id, timeout=30.0)
    elapsed = time.perf_counter() - t0

    assert final["status"] == "completed"
    assert final["completed_files"] == 8
    assert elapsed < 25.0

    q_metrics = platform_client.get("/api/v1/orchestrator/queues")
    assert q_metrics.status_code == 200
    body = q_metrics.json()
    pdf_queue = [q for q in body["queues"] if q["name"] == "pdf"][0]
    assert pdf_queue["concurrency_limit"] >= 1
    assert body["limits"]["max_batch_files"] >= 1
