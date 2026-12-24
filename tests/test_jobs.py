import asyncio

import pymupdf as fitz

from app.config import Settings
from app.jobs import JobStore
from app.pdf_ops import merge
from app.storage import LocalStorage


def test_job_runner_stores_result(tmp_path):
    document = fitz.open()
    document.new_page().insert_text((72, 72), "job")
    data = document.tobytes()
    document.close()
    store = LocalStorage(tmp_path)
    jobs = JobStore(store, Settings(data_dir=tmp_path))

    async def run():
        job = await jobs.create("merge")
        await jobs.run(job, merge, [data, data])
        return job

    job = asyncio.run(run())
    assert job.status == "completed"
    assert len(job.result_keys) == 1
    assert store.exists(job.result_keys[0])

    # A separate worker's JobStore instance can load the persisted job from data/jobs/{id}.json
    worker2_jobs = JobStore(store, Settings(data_dir=tmp_path))
    loaded = worker2_jobs.get(job.id)
    assert loaded is not None
    assert loaded.status == "completed"
    assert loaded.result_keys == job.result_keys

    worker2_jobs.delete(job.id)
    assert worker2_jobs.get(job.id) is None


def test_ocr_pdf_paddle_fallback_and_clear_error():
    from unittest.mock import patch
    from app.advanced_ops import ocr_pdf

    doc = fitz.open()
    doc.new_page()  # blank/image-like page with <25 chars
    pdf_bytes = doc.tobytes()
    doc.close()

    # Fallback succeeds when PaddleOCR mock is available
    with (
        patch("shutil.which", return_value=None),
        patch("app.ai.services.ocr_service._get_paddle_ocr", return_value=object()),
        patch("app.ai.services.ocr_service.extract_text_with_ocr", return_value=("OCR Recognized Line", 0.94)),
    ):
        res = ocr_pdf(pdf_bytes)
        assert res.metadata["ocr_pages"] == 1
        out_doc = fitz.open(stream=res.content, filetype="pdf")
        assert "OCR Recognized Line" in out_doc[0].get_text()
        out_doc.close()
