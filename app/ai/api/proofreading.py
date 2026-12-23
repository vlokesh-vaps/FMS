from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, File, Form, UploadFile

from ..config import AISettings, get_ai_settings
from ..schemas import AIJobResponse, ProofreadExportRequest, TenantContext
from ..security.auth import require_feature
from ..services.document_parser import parse_document
from ..services.proofreading_service import export_proofread_document, proofread_document
from ..utils.temp_storage import TempJobWorkspace, read_validated_upload
from ..workers.job_manager import AIJobManager, AIJobRecord
from .deps import build_ai_warnings, get_job_manager

router = APIRouter(prefix="/api/v1/proofreading", tags=["AI Document Proofreading"])


@router.post("/correct", response_model=AIJobResponse)
async def proofread_endpoint(
    file: UploadFile = File(...),
    tone: str = Form("professional"),
    tenant: TenantContext = Depends(require_feature("proofreading")),
    settings: AISettings = Depends(get_ai_settings),
    jobs: AIJobManager = Depends(get_job_manager),
):
    data, safe_name, ext = await read_validated_upload(file, settings)
    job_id = jobs.new_job_id()

    def _run():
        with TempJobWorkspace(settings, tenant.mi_id, job_id) as ws:
            ws.write_input(safe_name, data)
            parsed = parse_document(data, file.filename or safe_name, ext)
            return proofread_document(parsed, tone, settings)

    result = await asyncio.to_thread(_run)
    rec = AIJobRecord(
        job_id=job_id,
        mi_id=tenant.mi_id,
        feature="proofreading",
        status="completed",
        progress=100,
        result=result,
    )
    await jobs.save_job(rec)
    return AIJobResponse(
        job_id=job_id,
        feature="proofreading",
        status="completed",
        progress=100,
        sync=True,
        result=result,
        warnings=build_ai_warnings(result),
        correlation_id=tenant.correlation_id,
    )


@router.post("/export", response_model=AIJobResponse)
async def proofread_export_endpoint(
    body: ProofreadExportRequest,
    tenant: TenantContext = Depends(require_feature("proofreading")),
    settings: AISettings = Depends(get_ai_settings),
    jobs: AIJobManager = Depends(get_job_manager),
):
    job_id = jobs.new_job_id()
    out_bytes, out_name, media_type = await asyncio.to_thread(
        export_proofread_document,
        body.original_text,
        body.suggestions,
        body.output_format,
        body.title,
    )
    ws = TempJobWorkspace(settings, tenant.mi_id, job_id).create()
    ws.write_output(out_name, out_bytes)

    rec = AIJobRecord(
        job_id=job_id,
        mi_id=tenant.mi_id,
        feature="proofreading",
        status="completed",
        progress=100,
        output_filename=out_name,
        output_media_type=media_type,
    )
    await jobs.save_job(rec)
    return AIJobResponse(
        job_id=job_id,
        feature="proofreading",
        status="completed",
        progress=100,
        sync=True,
        download_url=jobs.build_download_url(job_id, tenant.mi_id),
        download_filename=out_name,
        correlation_id=tenant.correlation_id,
    )
