from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from ..config import AISettings, get_ai_settings
from ..schemas import AIJobResponse, TenantContext
from ..security.auth import require_feature
from ..services.document_parser import parse_document
from ..services.tts_service import SUPPORTED_TTS_LANGUAGES, synthesize_speech
from ..utils.temp_storage import TempJobWorkspace, read_validated_upload
from ..workers.job_manager import AIJobManager, AIJobRecord
from .deps import get_job_manager

router = APIRouter(prefix="/api/v1/tts", tags=["AI Text-to-Speech"])


@router.get("/languages")
async def list_tts_languages():
    return {"languages": SUPPORTED_TTS_LANGUAGES}


@router.post("/synthesize", response_model=AIJobResponse)
async def synthesize_endpoint(
    file: UploadFile | None = File(default=None),
    text: str = Form(""),
    language: str = Form("en"),
    slow: bool = Form(False),
    tenant: TenantContext = Depends(require_feature("tts")),
    settings: AISettings = Depends(get_ai_settings),
    jobs: AIJobManager = Depends(get_job_manager),
):
    if file is None and not text.strip():
        raise HTTPException(status_code=400, detail="Provide either a document file or text for Text-to-Speech")

    job_id = jobs.new_job_id()
    source_text = text.strip()

    if file is not None:
        data, safe_name, ext = await read_validated_upload(file, settings)

        def _parse() -> str:
            with TempJobWorkspace(settings, tenant.mi_id, job_id) as ws:
                ws.write_input(safe_name, data)
                parsed = parse_document(data, file.filename or safe_name, ext)
                return "\n".join(parsed.all_paragraphs) or parsed.full_text

        source_text = await asyncio.to_thread(_parse)

    try:
        audio_bytes, meta = await asyncio.to_thread(synthesize_speech, source_text, language, slow)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    out_name = f"speech_{meta['language']}.mp3"
    ws = TempJobWorkspace(settings, tenant.mi_id, job_id).create()
    ws.write_output(out_name, audio_bytes)

    rec = AIJobRecord(
        job_id=job_id,
        mi_id=tenant.mi_id,
        feature="tts",
        status="completed",
        progress=100,
        result=meta,
        output_filename=out_name,
        output_media_type="audio/mpeg",
    )
    await jobs.save_job(rec)
    return AIJobResponse(
        job_id=job_id,
        feature="tts",
        status="completed",
        progress=100,
        sync=True,
        result=meta,
        download_url=jobs.build_download_url(job_id, tenant.mi_id),
        download_filename=out_name,
        correlation_id=tenant.correlation_id,
    )
