from __future__ import annotations

import asyncio
import base64
import io
import json
import time
from pathlib import Path

import pymupdf as fitz
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.advanced_ops import page_numbers, watermark
from app.batch import BatchManager
from app.config import Settings
from app.conversions_advanced import render_xlsx_preview
from app.jobs import JobStore
from app.main import _content_disposition, app
from app.pdf_ops import compress, split
from app.storage import LocalStorage
from app.validation import validate_conversion_settings


def _sample_pdf(pages: int = 3, rotation: int = 0) -> bytes:
    doc = fitz.open()
    for i in range(1, pages + 1):
        pg = doc.new_page(width=595, height=842)
        pg.insert_text((72, 90), f"Sample content for page {i}", fontsize=14)
        if rotation:
            pg.set_rotation(rotation)
    out = doc.tobytes()
    doc.close()
    return out


def test_jobstore_reloads_non_terminal_job_from_disk(tmp_path: Path):
    """Multi-worker fix (Issues #1, #6, #12, #15): stale 'processing' cache must refresh when another worker completes."""
    store = LocalStorage(tmp_path)
    cfg = Settings(data_dir=tmp_path)
    worker_a = JobStore(store, cfg)
    worker_b = JobStore(store, cfg)

    async def run():
        job = await worker_a.create("split", original_bytes=123)
        # Worker B caches the job while it is still queued/processing.
        cached_b = worker_b.get(job.id)
        assert cached_b is not None
        assert cached_b.status == "queued"

        # Worker A completes the job and persists updated JSON to disk.
        await worker_a.run(job, lambda d: split(d, "1", False, False), _sample_pdf(2))

        # Worker B must now see status == "completed" and populated result_keys.
        refreshed_b = worker_b.get(job.id)
        assert refreshed_b is not None
        assert refreshed_b.status == "completed"
        assert len(refreshed_b.result_keys) == 1
        assert refreshed_b.result_names[0].endswith(".pdf")

    asyncio.run(run())


def test_batch_manager_reloads_non_terminal_batch_from_disk(tmp_path: Path):
    """Multi-worker fix (Issues #6, #11): stale cached batch refreshes from disk."""
    store = LocalStorage(tmp_path)
    cfg = Settings(data_dir=tmp_path, redis_url="")
    worker_a = BatchManager(store, cfg)
    worker_b = BatchManager(store, cfg)

    async def run():
        pdf = _sample_pdf(1)
        batch = await worker_a.create_and_start_batch(
            tool="compress",
            tenant_id="public",
            files=[("doc.pdf", pdf)],
            options={"quality": "recommended"},
            operation_factory=lambda _fn, raw, _opt: (lambda _arg: compress(raw, "recommended")),
        )
        # Worker B caches an early snapshot
        early = await worker_b.get_batch(batch.batch_id, "public")
        assert early is not None

        # Wait for Worker A to finish
        deadline = time.time() + 10.0
        while time.time() < deadline:
            cur = await worker_a.get_batch(batch.batch_id, "public")
            if cur and cur.status == "completed":
                break
            await asyncio.sleep(0.05)

        refreshed_b = await worker_b.get_batch(batch.batch_id, "public")
        assert refreshed_b is not None
        assert refreshed_b.status == "completed"
        serialized_b = worker_b.serialize_batch(refreshed_b)
        assert serialized_b["completed_files"] == 1
        assert serialized_b["expires_at"]  # ISO string present

    asyncio.run(run())


def test_validation_accepts_visual_replica_and_visual_modes():
    """Issues #9 and #10: PDF to Word 'visual_replica' (Exact Layout) and 'visual' modes must pass validation."""
    for mode in ("advanced", "editable", "layout", "ocr", "visual", "visual_replica"):
        validate_conversion_settings("pdf-to-word", {"conversion_mode": mode})

    with pytest.raises(ValueError, match="Invalid PDF to Word conversion mode"):
        validate_conversion_settings("pdf-to-word", {"conversion_mode": "nonexistent_mode"})


def test_content_disposition_preserves_spaces_and_unicode():
    """Issue #2: safe RFC 5987 Content-Disposition for inline previews and downloads."""
    hdr = _content_disposition("2026-12-04 14-59-24 (1).pdf", inline=True)
    assert hdr.startswith("inline;")
    assert 'filename="2026-12-04 14-59-24 (1).pdf"' in hdr
    assert "filename*=UTF-8''2026-12-04%2014-59-24%20(1).pdf" in hdr


def test_compress_accepts_custom_advanced_parameters():
    """Issue #4: Compress PDF supports custom DPI, JPEG quality, and strip_streams."""
    data = _sample_pdf(2)
    res = compress(data, quality="recommended", target_dpi=96, jpeg_quality=60, strip_streams=True)
    assert res.content.startswith(b"%PDF-")


def test_watermark_bottom_right_text_and_image_visible():
    """Issue #13: Watermark Bottom Right works cleanly for both text and image inside page bounds."""
    pdf_data = _sample_pdf(1)

    text_wm = watermark(pdf_data, "VAPS", opacity=0.4, rotation=45, position="bottom-right", font_size=36)
    doc = fitz.open(stream=text_wm.content, filetype="pdf")
    try:
        assert "VAPS" in doc[0].get_text()
    finally:
        doc.close()

    img = Image.new("RGB", (120, 60), color=(220, 38, 38))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    b64 = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

    img_wm = watermark(pdf_data, "", opacity=0.5, rotation=0, position="bottom-right", image_base64=b64)
    idoc = fitz.open(stream=img_wm.content, filetype="pdf")
    try:
        assert len(idoc[0].get_images()) == 1
    finally:
        idoc.close()


def test_page_numbers_stamps_visible_numbers_and_rejects_empty_range():
    """Issue #14: Page numbers must be visibly stamped and reject invalid/empty ranges instead of silently no-oping."""
    pdf_data = _sample_pdf(3)
    res = page_numbers(pdf_data, start=1, position="bottom-center", number_format="1", start_page=1, end_page=3)
    doc = fitz.open(stream=res.content, filetype="pdf")
    try:
        for i in range(3):
            txt = doc[i].get_text()
            assert str(i + 1) in txt
    finally:
        doc.close()

    # Empty / out-of-range page selection must raise instead of returning unnumbered PDF
    with pytest.raises(ValueError, match="outside this document's pages"):
        page_numbers(pdf_data, start=1, start_page=1234, end_page=3)

    # Rotated PDF page still receives page number text
    rot_pdf = _sample_pdf(2, rotation=90)
    res_rot = page_numbers(rot_pdf, start=1, position="bottom-center", number_format="page_x")
    rdoc = fitz.open(stream=res_rot.content, filetype="pdf")
    try:
        assert "Page 1" in rdoc[0].get_text()
        assert "Page 2" in rdoc[1].get_text()
    finally:
        rdoc.close()


def test_render_xlsx_preview_skips_blank_rows():
    """Issue #11: Excel preview filters blank rows and closes workbook cleanly."""
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Combined Data"
    ws.append([None, None])
    buf = io.BytesIO()
    wb.save(buf)
    prev = render_xlsx_preview(buf.getvalue())
    assert prev["sheet_count"] == 1
    assert prev["sheets"][0]["rows"] == []


def test_pdf_result_inline_query_param_for_jobs_and_batches():
    """Issue #2: inline=1 serves PDF inline with real filename for browser PDF viewer Save As."""
    client = TestClient(app)
    pdf_data = _sample_pdf(2)
    resp = client.post(
        "/api/v1/tools/split/jobs",
        data={"ranges": "1", "merge_ranges": "true"},
        files={"files": ("My Report (Final).pdf", pdf_data, "application/pdf")},
    )
    assert resp.status_code == 202
    job_id = resp.json()["id"]

    deadline = time.time() + 10.0
    st = None
    while time.time() < deadline:
        r = client.get(f"/api/v1/jobs/{job_id}")
        st = r.json()
        if st["status"] in {"completed", "failed"}:
            break
        time.sleep(0.05)

    assert st and st["status"] == "completed"
    inline_dl = client.get(f"{st['download_url']}?inline=1")
    assert inline_dl.status_code == 200
    assert "inline;" in inline_dl.headers.get("content-disposition", "")
    assert "My Report (Final).pdf" in inline_dl.headers.get("content-disposition", "")
