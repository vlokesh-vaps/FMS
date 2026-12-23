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
