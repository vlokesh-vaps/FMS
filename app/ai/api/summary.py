from __future__ import annotations

import asyncio

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, UploadFile

from ..config import AISettings, get_ai_settings
from ..schemas import AIJobResponse, TenantContext
from ..security.auth import require_feature
from ..services.document_parser import parse_document
from ..services.summary_service import summarize_document
from ..utils.temp_storage import TempJobWorkspace, read_validated_upload
from ..workers.job_manager import AIJobManager, AIJobRecord
from .deps import build_ai_warnings, get_job_manager

router = APIRouter(prefix="/api/v1/summary", tags=["AI Document Summary"])


@router.post("/summarize", response_model=AIJobResponse)
async def summarize_endpoint(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    detail_level: str = Form("standard"),
    export_format: str = Form("pdf"),
    tenant: TenantContext = Depends(require_feature("summary")),
    settings: AISettings = Depends(get_ai_settings),
    jobs: AIJobManager = Depends(get_job_manager),
):
    data, safe_name, ext = await read_validated_upload(file, settings)
    job_id = jobs.new_job_id()
    is_sync = len(data) <= settings.sync_size_threshold_bytes

    def _run_sync_or_async() -> tuple[dict, bytes, str, str]:
        with TempJobWorkspace(settings, tenant.mi_id, job_id) as ws:
            ws.write_input(safe_name, data)
            parsed = parse_document(data, file.filename or safe_name, ext)
            result, pdf_bytes, docx_bytes = summarize_document(parsed, detail_level, settings)
            if export_format == "docx":
                return result, docx_bytes, "summary_report.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            return result, pdf_bytes, "summary_report.pdf", "application/pdf"

    if is_sync:
        result, out_bytes, out_name, media_type = await asyncio.to_thread(_run_sync_or_async)
        ws = TempJobWorkspace(settings, tenant.mi_id, job_id).create()
        ws.write_output(out_name, out_bytes)
        rec = AIJobRecord(
            job_id=job_id,
            mi_id=tenant.mi_id,
            feature="summary",
            status="completed",
            progress=100,
            result=result,
            output_filename=out_name,
            output_media_type=media_type,
        )
        await jobs.save_job(rec)
        return AIJobResponse(
            job_id=job_id,
            feature="summary",
            status="completed",
            progress=100,
            sync=True,
            result=result,
            download_url=jobs.build_download_url(job_id, tenant.mi_id),
            download_filename=out_name,
            warnings=build_ai_warnings(result),
            correlation_id=tenant.correlation_id,
        )

    rec = AIJobRecord(job_id=job_id, mi_id=tenant.mi_id, feature="summary", status="queued", progress=5)
    await jobs.save_job(rec)

    async def _bg():
        rec.status = "processing"
        rec.progress = 20
        await jobs.save_job(rec)
        try:
            result, out_bytes, out_name, media_type = await asyncio.to_thread(_run_sync_or_async)
            ws = TempJobWorkspace(settings, tenant.mi_id, job_id).create()
            ws.write_output(out_name, out_bytes)
            rec.status = "completed"
            rec.progress = 100
            rec.result = result
            rec.output_filename = out_name
            rec.output_media_type = media_type
        except Exception as exc:
            rec.status = "failed"
            rec.error = str(exc)
        await jobs.save_job(rec)

    background_tasks.add_task(_bg)
    return AIJobResponse(
        job_id=job_id,
        feature="summary",
        status="queued",
        progress=5,
        sync=False,
        correlation_id=tenant.correlation_id,
    )
