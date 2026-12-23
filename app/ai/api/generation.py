from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends

from ..config import AISettings, get_ai_settings
from ..schemas import AIJobResponse, GenerationCreateRequest, GenerationExportRequest, TenantContext
from ..security.auth import require_feature
from ..services.generation_service import export_generated_document, generate_document_draft
from ..utils.temp_storage import TempJobWorkspace
from ..workers.job_manager import AIJobManager, AIJobRecord
from .deps import build_ai_warnings, get_job_manager

router = APIRouter(prefix="/api/v1/generation", tags=["AI Document Generation"])


@router.post("/create", response_model=AIJobResponse)
async def create_document_endpoint(
    body: GenerationCreateRequest,
    tenant: TenantContext = Depends(require_feature("generation")),
    settings: AISettings = Depends(get_ai_settings),
    jobs: AIJobManager = Depends(get_job_manager),
):
    job_id = jobs.new_job_id()
    result = await asyncio.to_thread(
        generate_document_draft,
        body.document_type,
        body.instructions,
        body.template_name,
        body.tone,
        body.context_details,
        settings,
    )
    rec = AIJobRecord(
        job_id=job_id,
        mi_id=tenant.mi_id,
        feature="generation",
        status="completed",
        progress=100,
        result=result,
    )
    await jobs.save_job(rec)
    return AIJobResponse(
        job_id=job_id,
        feature="generation",
        status="completed",
        progress=100,
        sync=True,
        result=result,
        warnings=build_ai_warnings(result),
        correlation_id=tenant.correlation_id,
    )


@router.post("/export", response_model=AIJobResponse)
async def export_document_endpoint(
    body: GenerationExportRequest,
    tenant: TenantContext = Depends(require_feature("generation")),
    settings: AISettings = Depends(get_ai_settings),
    jobs: AIJobManager = Depends(get_job_manager),
):
    job_id = jobs.new_job_id()
    out_bytes, out_name, media_type = await asyncio.to_thread(
        export_generated_document, body.title, body.content, body.output_format
    )
    ws = TempJobWorkspace(settings, tenant.mi_id, job_id).create()
    ws.write_output(out_name, out_bytes)

    rec = AIJobRecord(
        job_id=job_id,
        mi_id=tenant.mi_id,
        feature="generation",
        status="completed",
        progress=100,
        output_filename=out_name,
        output_media_type=media_type,
    )
    await jobs.save_job(rec)
    return AIJobResponse(
        job_id=job_id,
        feature="generation",
        status="completed",
        progress=100,
        sync=True,
        download_url=jobs.build_download_url(job_id, tenant.mi_id),
        download_filename=out_name,
        correlation_id=tenant.correlation_id,
    )
