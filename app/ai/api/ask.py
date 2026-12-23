from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from ..config import AISettings, get_ai_settings
from ..schemas import AskQueryRequest, TenantContext
from ..security.auth import require_feature
from ..services.ask_service import (
    answer_document_question,
    build_document_chunks,
    deserialize_chunks,
    serialize_chunks,
)
from ..services.document_parser import parse_document
from ..utils.temp_storage import TempJobWorkspace, read_validated_upload
from ..workers.job_manager import AIJobManager, AIJobRecord
from .deps import build_ai_warnings, get_job_manager

router = APIRouter(prefix="/api/v1/ask", tags=["AI Ask My Documents"])


@router.post("/index")
async def index_documents_for_ask(
    files: list[UploadFile] = File(...),
    tenant: TenantContext = Depends(require_feature("ask")),
    settings: AISettings = Depends(get_ai_settings),
    jobs: AIJobManager = Depends(get_job_manager),
):
    """Upload & parse document(s) into an ephemeral per-job chunk index (auto-cleaned on TTL)."""
    if not files or len(files) > 5:
        raise HTTPException(status_code=400, detail="Upload between 1 and 5 documents")

    validated = [await read_validated_upload(f, settings) for f in files]
    original_names = [f.filename or safe for f, (_, safe, _) in zip(files, validated)]
    job_id = jobs.new_job_id()

    def _parse_and_chunk():
        parsed_docs = [
            parse_document(data, orig_name, ext)
            for (data, _, ext), orig_name in zip(validated, original_names)
        ]
        chunks = build_document_chunks(parsed_docs)
        return chunks, sum(len(d.pages) for d in parsed_docs)

    chunks, total_pages = await asyncio.to_thread(_parse_and_chunk)
    ws = TempJobWorkspace(settings, tenant.mi_id, job_id).create()
    ws.write_output("chunks.json", serialize_chunks(chunks))

    rec = AIJobRecord(
        job_id=job_id,
        mi_id=tenant.mi_id,
        feature="ask",
        status="completed",
        progress=100,
        result={"documents": original_names, "total_pages": total_pages, "chunk_count": len(chunks)},
    )
    await jobs.save_job(rec)
    return {
        "job_id": job_id,
        "documents": original_names,
        "total_pages": total_pages,
        "chunk_count": len(chunks),
        "correlation_id": tenant.correlation_id,
    }


@router.post("/query")
async def query_documents(
    body: AskQueryRequest,
    tenant: TenantContext = Depends(require_feature("ask")),
    settings: AISettings = Depends(get_ai_settings),
    jobs: AIJobManager = Depends(get_job_manager),
):
    """Stateless Q&A against an indexed temporary job (history is passed in-memory per request)."""
    rec = await jobs.get_job(body.job_id, tenant.mi_id)
    if not rec or rec.feature != "ask":
        raise HTTPException(status_code=404, detail="Document session expired or not found")

    ws = TempJobWorkspace(settings, tenant.mi_id, body.job_id)
    chunk_path = ws.safe_path("output", "chunks.json")
    if not chunk_path.exists():
        raise HTTPException(status_code=404, detail="Temporary document index has expired")

    chunks = deserialize_chunks(chunk_path.read_bytes())
    answer = await asyncio.to_thread(
        answer_document_question, chunks, body.question, body.history, settings
    )
    return {
        "job_id": body.job_id,
        "question": body.question,
        **answer,
        "warnings": build_ai_warnings(answer),
        "correlation_id": tenant.correlation_id,
    }
