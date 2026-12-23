from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from ..config import AISettings, get_ai_settings
from ..schemas import AIJobResponse, TenantContext
from ..security.auth import require_feature
from ..services.classification_service import classify_document
from ..services.document_parser import parse_document
from ..utils.temp_storage import TempJobWorkspace, read_validated_upload
from ..workers.job_manager import AIJobManager, AIJobRecord
from .deps import build_ai_warnings, get_job_manager

router = APIRouter(prefix="/api/v1/classification", tags=["AI Smart Document Classification"])


@router.post("/classify", response_model=AIJobResponse)
async def classify_single(
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(require_feature("classification")),
    settings: AISettings = Depends(get_ai_settings),
    jobs: AIJobManager = Depends(get_job_manager),
):
    data, safe_name, ext = await read_validated_upload(file, settings)
    job_id = jobs.new_job_id()

    def _run():
        with TempJobWorkspace(settings, tenant.mi_id, job_id) as ws:
            ws.write_input(safe_name, data)
            parsed = parse_document(data, file.filename or safe_name, ext)
            return classify_document(parsed, settings)

    result = await asyncio.to_thread(_run)
    rec = AIJobRecord(job_id=job_id, mi_id=tenant.mi_id, feature="classification", status="completed", progress=100, result=result)
    await jobs.save_job(rec)
    return AIJobResponse(
        job_id=job_id,
        feature="classification",
        status="completed",
        progress=100,
        sync=True,
        result=result,
        warnings=build_ai_warnings(result),
        correlation_id=tenant.correlation_id,
    )


@router.post("/bulk", response_model=AIJobResponse)
async def classify_bulk(
    files: list[UploadFile] = File(...),
    tenant: TenantContext = Depends(require_feature("classification")),
    settings: AISettings = Depends(get_ai_settings),
    jobs: AIJobManager = Depends(get_job_manager),
):
    if not files or len(files) > 20:
        raise HTTPException(status_code=400, detail="Upload between 1 and 20 files for bulk classification")
    validated = [await read_validated_upload(f, settings) for f in files]
    orig_names = [f.filename or safe for f, (_, safe, _) in zip(files, validated)]
    job_id = jobs.new_job_id()

    def _run():
        items = []
        with TempJobWorkspace(settings, tenant.mi_id, job_id) as ws:
            for (data, safe_name, ext), orig in zip(validated, orig_names):
                ws.write_input(safe_name, data)
                parsed = parse_document(data, orig, ext)
                items.append(classify_document(parsed, settings))
        return {"files_processed": len(items), "classifications": items, "auto_moved_in_fms": False}

    result = await asyncio.to_thread(_run)
    rec = AIJobRecord(job_id=job_id, mi_id=tenant.mi_id, feature="classification", status="completed", progress=100, result=result)
    await jobs.save_job(rec)
    return AIJobResponse(
        job_id=job_id,
        feature="classification",
        status="completed",
        progress=100,
        sync=True,
        result=result,
        warnings=build_ai_warnings(result),
        correlation_id=tenant.correlation_id,
    )
