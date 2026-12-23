from __future__ import annotations

import asyncio
import json
import secrets
import time
from dataclasses import asdict, dataclass, field
from typing import Any

from ..config import AISettings
from ..security.auth import create_download_token
from ..utils.temp_storage import TempJobWorkspace, cleanup_expired_temp_dirs


@dataclass
class AIJobRecord:
    job_id: str
    mi_id: str
    feature: str
    status: str = "queued"
    progress: int = 0
    result: dict[str, Any] | None = None
    output_filename: str | None = None
    output_media_type: str | None = None
    error: str | None = None
    created_at: float = field(default_factory=time.time)
    cancelled: bool = False


class AIJobManager:
    """Stateless ephemeral job coordinator using async Redis (TTL-only) + temp files."""

    def __init__(self, settings: AISettings):
        self.settings = settings
        self._memory_jobs: dict[str, AIJobRecord] = {}
        self._lock = asyncio.Lock()
        self._redis = None
        if settings.redis_url:
            try:
                import redis.asyncio as aioredis

                self._redis = aioredis.from_url(
                    settings.redis_url,
                    decode_responses=True,
                    max_connections=50,
                )
            except Exception:
                self._redis = None

    def new_job_id(self) -> str:
        return secrets.token_urlsafe(12)

    async def save_job(self, record: AIJobRecord) -> None:
        if self._redis is not None:
            try:
                key = f"ai_doc_job:{record.mi_id}:{record.job_id}"
                await self._redis.setex(
                    key,
                    self.settings.redis_job_ttl_seconds,
                    json.dumps(asdict(record)),
                )
            except Exception:
                pass
        async with self._lock:
            self._memory_jobs[record.job_id] = record

    async def get_job(self, job_id: str, mi_id: str) -> AIJobRecord | None:
        if self._redis is not None:
            try:
                raw = await self._redis.get(f"ai_doc_job:{mi_id}:{job_id}")
                if raw:
                    return AIJobRecord(**json.loads(raw))
            except Exception:
                pass
        async with self._lock:
            rec = self._memory_jobs.get(job_id)
            if rec and rec.mi_id == mi_id:
                return rec
        return None

    async def cancel_job(self, job_id: str, mi_id: str) -> AIJobRecord | None:
        rec = await self.get_job(job_id, mi_id)
        if not rec:
            return None
        rec.cancelled = True
        rec.status = "cancelled"
        await self.save_job(rec)
        TempJobWorkspace(self.settings, mi_id, job_id).cleanup()
        return rec

    def build_download_url(self, job_id: str, mi_id: str) -> str:
        dt = create_download_token(job_id, mi_id, self.settings)
        return f"/api/v1/ai/jobs/{job_id}/result?dt={dt}"

    def purge_expired(self) -> int:
        now = time.time()
        expired_ids = [
            jid for jid, rec in list(self._memory_jobs.items())
            if now - rec.created_at > self.settings.temp_retention_seconds
        ]
        for jid in expired_ids:
            self._memory_jobs.pop(jid, None)
        return cleanup_expired_temp_dirs(self.settings)
