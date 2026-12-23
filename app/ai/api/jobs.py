from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from ..config import AISettings, get_ai_settings
from ..schemas import AIJobResponse, TenantContext
from ..security.auth import issue_dev_token, verify_download_token, verify_fms_token
from ..utils.temp_storage import TempJobWorkspace
from ..workers.job_manager import AIJobManager
from .deps import get_job_manager

router = APIRouter(tags=["AI Jobs & Health"])


@router.get("/api/v1/ai/health")
async def ai_health(settings: AISettings = Depends(get_ai_settings), jobs: AIJobManager = Depends(get_job_manager)):
    redis_status = "disabled"
    if settings.redis_url:
        redis_status = "connected" if jobs._redis is not None else "unavailable"
    return {
        "status": "ok",
        "service": "AI Document Intelligence",
        "stateless": True,
        "redis": redis_status,
        "temp_dir_writable": settings.temp_dir.exists(),
    }


@router.post("/api/v1/ai/dev-token")
async def dev_token(settings: AISettings = Depends(get_ai_settings)):
    """Development-only helper to mint a short-lived FMS-compatible JWT."""
    token = issue_dev_token(settings=settings)
    return {"access_token": token, "token_type": "bearer", "expires_in": 900}


@router.get("/api/v1/ai/jobs/{job_id}", response_model=AIJobResponse)
async def get_ai_job(
    job_id: str,
    tenant: TenantContext = Depends(verify_fms_token),
    jobs: AIJobManager = Depends(get_job_manager),
):
    rec = await jobs.get_job(job_id, tenant.mi_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Job not found")
    return AIJobResponse(
        job_id=rec.job_id,
        feature=rec.feature,
        status=rec.status,  # type: ignore[arg-type]
        progress=rec.progress,
        result=rec.result,
        download_url=jobs.build_download_url(rec.job_id, tenant.mi_id) if rec.output_filename else None,
        download_filename=rec.output_filename,
        error=rec.error,
        correlation_id=tenant.correlation_id,
    )


@router.get("/api/v1/ai/jobs/{job_id}/result")
async def download_ai_result(
    job_id: str,
    dt: str = Query(..., description="Short-lived signed download token"),
    tenant: TenantContext = Depends(verify_fms_token),
    settings: AISettings = Depends(get_ai_settings),
    jobs: AIJobManager = Depends(get_job_manager),
):
    if not verify_download_token(dt, job_id, tenant.mi_id, settings):
        raise HTTPException(status_code=403, detail="Invalid or expired download token")
    rec = await jobs.get_job(job_id, tenant.mi_id)
    if not rec or not rec.output_filename:
        raise HTTPException(status_code=404, detail="Output file not found or expired")
    ws = TempJobWorkspace(settings, tenant.mi_id, job_id)
    out_path = ws.safe_path("output", rec.output_filename)
    if not out_path.exists():
        raise HTTPException(status_code=404, detail="Output file has expired")
    return Response(
        content=out_path.read_bytes(),
        media_type=rec.output_media_type or "application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{rec.output_filename}"'},
    )


@router.post("/api/v1/ai/jobs/{job_id}/cancel")
async def cancel_ai_job(
    job_id: str,
    tenant: TenantContext = Depends(verify_fms_token),
    jobs: AIJobManager = Depends(get_job_manager),
):
    rec = await jobs.cancel_job(job_id, tenant.mi_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"job_id": job_id, "status": "cancelled", "correlation_id": tenant.correlation_id}
