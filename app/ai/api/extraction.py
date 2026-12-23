from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from ..config import AISettings, get_ai_settings
from ..schemas import AIJobResponse, TenantContext
from ..security.auth import require_feature
from ..services.document_parser import build_csv_bytes, build_xlsx_bytes, parse_document
from ..services.extraction_service import extract_document_data
from ..utils.temp_storage import TempJobWorkspace, read_validated_upload
from ..workers.job_manager import AIJobManager, AIJobRecord
from .deps import build_ai_warnings, get_job_manager

router = APIRouter(prefix="/api/v1/extraction", tags=["AI Data Extraction"])


@router.post("/extract", response_model=AIJobResponse)
async def extract_single(
    file: UploadFile = File(...),
    template_type: str = Form("general"),
    custom_fields: str = Form(""),
    export_format: str = Form("xlsx"),
    tenant: TenantContext = Depends(require_feature("extraction")),
    settings: AISettings = Depends(get_ai_settings),
    jobs: AIJobManager = Depends(get_job_manager),
):
    data, safe_name, ext = await read_validated_upload(file, settings)
    fields_list = [f.strip() for f in custom_fields.split(",") if f.strip()]
    job_id = jobs.new_job_id()

    def _run():
        with TempJobWorkspace(settings, tenant.mi_id, job_id) as ws:
            ws.write_input(safe_name, data)
            parsed = parse_document(data, file.filename or safe_name, ext)
            return extract_document_data(parsed, template_type, fields_list, settings)

    result, xlsx_bytes, csv_bytes, json_bytes = await asyncio.to_thread(_run)
    fmt_map = {
        "xlsx": ("extracted_data.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        "csv": ("extracted_data.csv", csv_bytes, "text/csv"),
        "json": ("extracted_data.json", json_bytes, "application/json"),
    }
    out_name, out_bytes, media_type = fmt_map.get(export_format, fmt_map["xlsx"])

    ws = TempJobWorkspace(settings, tenant.mi_id, job_id).create()
    ws.write_output(out_name, out_bytes)

    rec = AIJobRecord(
        job_id=job_id,
        mi_id=tenant.mi_id,
        feature="extraction",
        status="completed",
        progress=100,
        result=result,
        output_filename=out_name,
        output_media_type=media_type,
    )
    await jobs.save_job(rec)
    return AIJobResponse(
        job_id=job_id,
        feature="extraction",
        status="completed",
        progress=100,
        sync=True,
        result=result,
        download_url=jobs.build_download_url(job_id, tenant.mi_id),
        download_filename=out_name,
        warnings=build_ai_warnings(result),
        correlation_id=tenant.correlation_id,
    )


@router.post("/bulk", response_model=AIJobResponse)
async def extract_bulk(
    files: list[UploadFile] = File(...),
    template_type: str = Form("general"),
    custom_fields: str = Form(""),
    export_format: str = Form("xlsx"),
    tenant: TenantContext = Depends(require_feature("extraction")),
    settings: AISettings = Depends(get_ai_settings),
    jobs: AIJobManager = Depends(get_job_manager),
):
    if not files or len(files) > 20:
        raise HTTPException(status_code=400, detail="Upload between 1 and 20 files for bulk extraction")
    validated = [await read_validated_upload(f, settings) for f in files]
    orig_names = [f.filename or safe for f, (_, safe, _) in zip(files, validated)]
    fields_list = [f.strip() for f in custom_fields.split(",") if f.strip()]
    job_id = jobs.new_job_id()

    def _run():
        all_records = []
        per_file = []
        with TempJobWorkspace(settings, tenant.mi_id, job_id) as ws:
            for (data, safe_name, ext), orig in zip(validated, orig_names):
                ws.write_input(safe_name, data)
                parsed = parse_document(data, orig, ext)
                res, _, _, _ = extract_document_data(parsed, template_type, fields_list, settings)
                per_file.append(res)
                for rec in res["records"]:
                    all_records.append({"filename": orig, **rec})
        headers = ["Filename", "Field", "Value", "Source Page", "Confidence"]
        rows = [[r["filename"], r["field"], r["value"], r["page"], r["confidence"]] for r in all_records]
        return (
            {"files_processed": len(per_file), "total_records": len(all_records), "records": all_records, "documents": per_file},
            build_xlsx_bytes(headers, rows, "Bulk Extraction"),
            build_csv_bytes(headers, rows),
            json.dumps(all_records, indent=2, ensure_ascii=False).encode("utf-8"),
        )

    result, xlsx_bytes, csv_bytes, json_bytes = await asyncio.to_thread(_run)
    fmt_map = {
        "xlsx": ("bulk_extracted_data.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        "csv": ("bulk_extracted_data.csv", csv_bytes, "text/csv"),
        "json": ("bulk_extracted_data.json", json_bytes, "application/json"),
    }
    out_name, out_bytes, media_type = fmt_map.get(export_format, fmt_map["xlsx"])

    ws = TempJobWorkspace(settings, tenant.mi_id, job_id).create()
    ws.write_output(out_name, out_bytes)

    rec = AIJobRecord(
        job_id=job_id,
        mi_id=tenant.mi_id,
        feature="extraction",
        status="completed",
        progress=100,
        result=result,
        output_filename=out_name,
        output_media_type=media_type,
    )
    await jobs.save_job(rec)
    return AIJobResponse(
        job_id=job_id,
        feature="extraction",
        status="completed",
        progress=100,
        sync=True,
        result=result,
        download_url=jobs.build_download_url(job_id, tenant.mi_id),
        download_filename=out_name,
        warnings=build_ai_warnings(result),
        correlation_id=tenant.correlation_id,
    )
