from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from ..config import AISettings, get_ai_settings
from ..schemas import AIJobResponse, TenantContext
from ..security.auth import require_feature
from ..services.translation_service import SUPPORTED_INDIAN_LANGUAGES, translate_docx_bytes
from ..utils.temp_storage import TempJobWorkspace, read_validated_upload
from ..workers.job_manager import AIJobManager, AIJobRecord
from .deps import get_job_manager

router = APIRouter(prefix="/api/v1/translation", tags=["AI Document Translation"])


@router.get("/languages")
async def list_translation_languages():
    return {"languages": SUPPORTED_INDIAN_LANGUAGES}


@router.post("/translate", response_model=AIJobResponse)
async def translate_docx_endpoint(
    file: UploadFile = File(...),
    source_language: str = Form("auto"),
    target_language: str = Form("hi"),
    provider: str = Form("auto"),
    tenant: TenantContext = Depends(require_feature("translation")),
    settings: AISettings = Depends(get_ai_settings),
    jobs: AIJobManager = Depends(get_job_manager),
):
    data, safe_name, ext = await read_validated_upload(file, settings)
    if ext != ".docx":
        raise HTTPException(
            status_code=400,
            detail="AI Document Translation supports DOCX (.docx) files only",
        )

    job_id = jobs.new_job_id()

    def _run():
        with TempJobWorkspace(settings, tenant.mi_id, job_id) as ws:
            ws.write_input(safe_name, data)
            return translate_docx_bytes(data, source_language, target_language, provider, settings)

    try:
        translated_bytes, meta = await asyncio.to_thread(_run)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    out_name = f"translated_{meta['target_language']}.docx"
    ws = TempJobWorkspace(settings, tenant.mi_id, job_id).create()
    ws.write_output(out_name, translated_bytes)

    rec = AIJobRecord(
        job_id=job_id,
        mi_id=tenant.mi_id,
        feature="translation",
        status="completed",
        progress=100,
        result=meta,
        output_filename=out_name,
        output_media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    await jobs.save_job(rec)
    return AIJobResponse(
        job_id=job_id,
        feature="translation",
        status="completed",
        progress=100,
        sync=True,
        result=meta,
        download_url=jobs.build_download_url(job_id, tenant.mi_id),
        download_filename=out_name,
        correlation_id=tenant.correlation_id,
    )
