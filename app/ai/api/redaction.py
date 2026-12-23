from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from ..config import AISettings, get_ai_settings
from ..schemas import AIJobResponse, RedactionApplyRequest, TenantContext
from ..security.auth import require_feature
from ..services.document_parser import parse_document
from ..services.redaction_service import apply_permanent_pdf_redaction, detect_sensitive_data
from ..utils.temp_storage import TempJobWorkspace, read_validated_upload
from ..workers.job_manager import AIJobManager, AIJobRecord
from .deps import build_ai_warnings, get_job_manager

router = APIRouter(prefix="/api/v1/redaction", tags=["AI Sensitive Data Redaction"])


@router.post("/detect", response_model=AIJobResponse)
async def detect_endpoint(
    file: UploadFile = File(...),
    custom_patterns: str = Form(""),
    tenant: TenantContext = Depends(require_feature("redaction")),
    settings: AISettings = Depends(get_ai_settings),
    jobs: AIJobManager = Depends(get_job_manager),
):
    data, safe_name, ext = await read_validated_upload(file, settings)
    if ext != ".pdf":
        raise HTTPException(status_code=400, detail="Permanent redaction currently supports PDF documents")

    patterns = [p.strip() for p in custom_patterns.split(",") if p.strip()]
    job_id = jobs.new_job_id()

    ws = TempJobWorkspace(settings, tenant.mi_id, job_id).create()
    ws.write_input("source.pdf", data)

    def _run():
        parsed = parse_document(data, file.filename or safe_name, ext)
        return detect_sensitive_data(parsed, patterns, settings)

    result = await asyncio.to_thread(_run)
    rec = AIJobRecord(
        job_id=job_id,
        mi_id=tenant.mi_id,
        feature="redaction",
        status="completed",
        progress=100,
        result=result,
    )
    await jobs.save_job(rec)
    return AIJobResponse(
        job_id=job_id,
        feature="redaction",
        status="completed",
        progress=100,
        sync=True,
        result=result,
        warnings=build_ai_warnings(result),
        correlation_id=tenant.correlation_id,
    )


@router.post("/apply", response_model=AIJobResponse)
async def apply_endpoint(
    body: RedactionApplyRequest,
    tenant: TenantContext = Depends(require_feature("redaction")),
    settings: AISettings = Depends(get_ai_settings),
    jobs: AIJobManager = Depends(get_job_manager),
):
    rec = await jobs.get_job(body.job_id, tenant.mi_id)
    if not rec or rec.feature != "redaction":
        raise HTTPException(status_code=404, detail="Redaction session expired or not found")

    ws = TempJobWorkspace(settings, tenant.mi_id, body.job_id)
    source_path = ws.safe_path("input", "source.pdf")
    if not source_path.exists():
        raise HTTPException(status_code=404, detail="Temporary source document has expired")

    terms = [ent.text for ent in body.entities if ent.redact] + [t for t in body.custom_terms if t.strip()]
    if not terms:
        raise HTTPException(status_code=400, detail="Select at least one entity or custom term to redact")

    sanitized_bytes, verification = await asyncio.to_thread(
        apply_permanent_pdf_redaction, source_path.read_bytes(), terms
    )
    out_name = "redacted_sanitized.pdf"
    ws.write_output(out_name, sanitized_bytes)

    rec.output_filename = out_name
    rec.output_media_type = "application/pdf"
    rec.result = {"verification": verification, "redacted_terms_count": len(set(terms))}
    await jobs.save_job(rec)

    return AIJobResponse(
        job_id=body.job_id,
        feature="redaction",
        status="completed",
        progress=100,
        sync=True,
        result=rec.result,
        download_url=jobs.build_download_url(body.job_id, tenant.mi_id),
        download_filename=out_name,
        correlation_id=tenant.correlation_id,
    )
