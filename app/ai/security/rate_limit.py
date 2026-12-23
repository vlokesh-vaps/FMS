from __future__ import annotations

import asyncio
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager

from fastapi import HTTPException

from ..config import AISettings, get_ai_settings


class TenantRateLimiter:
    """Per-tenant (mi_id) sliding-window rate limiter and concurrency guard.

    Supports Redis (for multi-worker deployments) and an in-process fallback.
    """

    def __init__(self, settings: AISettings):
        self.settings = settings
        self._windows: dict[str, deque[float]] = defaultdict(deque)
        self._active_counts: dict[str, int] = defaultdict(int)
        self._lock = asyncio.Lock()
        self._global_sem = asyncio.Semaphore(settings.global_heavy_concurrency)
        self._redis = None
        if settings.redis_url:
            try:
                import redis.asyncio as aioredis

                self._redis = aioredis.from_url(settings.redis_url, decode_responses=True)
            except Exception:
                self._redis = None

    async def check_rate_limit(self, mi_id: str) -> None:
        now = time.time()
        window_start = now - 60.0
        limit = self.settings.tenant_rpm

        if self._redis is not None:
            try:
                key = f"ai_doc_rl:{mi_id}"
                pipe = self._redis.pipeline()
                pipe.zremrangebyscore(key, 0, window_start)
                pipe.zcard(key)
                pipe.zadd(key, {f"{now}:{id(pipe)}": now})
                pipe.expire(key, 65)
                _, current_count, _, _ = await pipe.execute()
                if int(current_count) >= limit:
                    raise HTTPException(
                        status_code=429,
                        detail=f"Tenant '{mi_id}' exceeded rate limit ({limit} req/min)",
                        headers={"Retry-After": "10"},
                    )
                return
            except HTTPException:
                raise
            except Exception:
                pass  # Fall back to in-process window if Redis is momentarily unreachable

        async with self._lock:
            dq = self._windows[mi_id]
            while dq and dq[0] < window_start:
                dq.popleft()
            if len(dq) >= limit:
                raise HTTPException(
                    status_code=429,
                    detail=f"Tenant '{mi_id}' exceeded rate limit ({limit} req/min)",
                    headers={"Retry-After": "10"},
                )
            dq.append(now)

    @asynccontextmanager
    async def acquire_slot(self, mi_id: str):
        async with self._lock:
            active = self._active_counts[mi_id]
            if active >= self.settings.tenant_max_concurrent:
                raise HTTPException(
                    status_code=429,
                    detail=f"Tenant '{mi_id}' has too many concurrent AI jobs ({self.settings.tenant_max_concurrent})",
                    headers={"Retry-After": "5"},
                )
            self._active_counts[mi_id] = active + 1

        try:
            async with self._global_sem:
                yield
        finally:
            async with self._lock:
                self._active_counts[mi_id] = max(0, self._active_counts[mi_id] - 1)


_limiter_instance: TenantRateLimiter | None = None


def get_rate_limiter() -> TenantRateLimiter:
    global _limiter_instance
    if _limiter_instance is None:
        _limiter_instance = TenantRateLimiter(get_ai_settings())
    return _limiter_instance
