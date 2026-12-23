from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from ..config import AISettings, get_ai_settings
from ..schemas import AIJobResponse, TenantContext
from ..security.auth import require_feature
from ..services.comparison_service import compare_documents
from ..services.document_parser import parse_document
from ..utils.temp_storage import TempJobWorkspace, read_validated_upload
from ..workers.job_manager import AIJobManager, AIJobRecord
from .deps import build_ai_warnings, get_job_manager

router = APIRouter(prefix="/api/v1/comparison", tags=["AI Document Comparison"])


@router.post("/compare", response_model=AIJobResponse)
async def compare_endpoint(
    file_a: UploadFile = File(...),
    file_b: UploadFile = File(...),
    export_format: str = Form("pdf"),
    tenant: TenantContext = Depends(require_feature("comparison")),
    settings: AISettings = Depends(get_ai_settings),
    jobs: AIJobManager = Depends(get_job_manager),
):
    data_a, name_a, ext_a = await read_validated_upload(file_a, settings)
    data_b, name_b, ext_b = await read_validated_upload(file_b, settings)
    if ext_a not in {".pdf", ".docx"} or ext_b not in {".pdf", ".docx"}:
        raise HTTPException(status_code=400, detail="Comparison supports PDF and DOCX files only")

    job_id = jobs.new_job_id()

    def _run():
        with TempJobWorkspace(settings, tenant.mi_id, job_id) as ws:
            ws.write_input(name_a, data_a)
            ws.write_input(name_b, data_b)
            doc_a = parse_document(data_a, file_a.filename or name_a, ext_a)
            doc_b = parse_document(data_b, file_b.filename or name_b, ext_b)
            return compare_documents(doc_a, doc_b, settings)

    result, pdf_bytes, docx_bytes = await asyncio.to_thread(_run)
    out_name = "comparison_report.docx" if export_format == "docx" else "comparison_report.pdf"
    out_bytes = docx_bytes if export_format == "docx" else pdf_bytes
    media_type = (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        if export_format == "docx"
        else "application/pdf"
    )

    ws = TempJobWorkspace(settings, tenant.mi_id, job_id).create()
    ws.write_output(out_name, out_bytes)

    rec = AIJobRecord(
        job_id=job_id,
        mi_id=tenant.mi_id,
        feature="comparison",
        status="completed",
        progress=100,
        result=result,
        output_filename=out_name,
        output_media_type=media_type,
    )
    await jobs.save_job(rec)
    return AIJobResponse(
        job_id=job_id,
        feature="comparison",
        status="completed",
        progress=100,
        sync=True,
        result=result,
        download_url=jobs.build_download_url(job_id, tenant.mi_id),
        download_filename=out_name,
        warnings=build_ai_warnings(result),
        correlation_id=tenant.correlation_id,
    )
