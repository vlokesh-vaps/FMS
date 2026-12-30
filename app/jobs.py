from __future__ import annotations

import asyncio
import json
import secrets
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .config import Settings
from .monitoring import get_monitor
from .orchestrator import get_orchestrator
from .pdf_ops import PdfOperationError, PdfResult
from .storage import Storage


@dataclass
class Job:
    id: str
    tool: str
    status: str = "queued"
    progress: int = 0
    error: str | None = None
    result_keys: list[str] = field(default_factory=list)
    result_names: list[str] = field(default_factory=list)
    result_types: list[str] = field(default_factory=list)
    result_sizes: list[int] = field(default_factory=list)
    original_bytes: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    expires_at: str = ""


class JobStore:
    def __init__(self, storage: Storage, settings: Settings):
        self.storage = storage
        self.settings = settings
        self.jobs: dict[str, Job] = {}
        self.jobs_dir: Path = Path(settings.data_dir) / "jobs"
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self._lock = asyncio.Lock()

    def _job_path(self, job_id: str) -> Path:
        safe_id = "".join(ch for ch in job_id if ch.isalnum() or ch in ("-", "_"))
        return self.jobs_dir / f"{safe_id}.json"

    def _save(self, job: Job) -> None:
        try:
            path = self._job_path(job.id)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(asdict(job)), encoding="utf-8")
            tmp.replace(path)
        except Exception:
            pass

    def _load_from_disk(self, job_id: str) -> Job | None:
        path = self._job_path(job_id)
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            job = Job(**data)
            self.jobs[job.id] = job
            return job
        except Exception:
            return None

    async def create(self, tool: str, original_bytes: int = 0) -> Job:
        job = Job(
            id=secrets.token_urlsafe(12),
            tool=tool,
            original_bytes=original_bytes,
            expires_at=(datetime.now(timezone.utc) + timedelta(hours=self.settings.job_retention_hours)).isoformat(),
        )
        async with self._lock:
            self.jobs[job.id] = job
            self._save(job)
        return job

    def get(self, job_id: str) -> Job | None:
        cached = self.jobs.get(job_id)
        # In multi-worker deployments, another worker may advance a queued/processing job
        # on disk after this worker cached an earlier snapshot. Always reload non-terminal jobs.
        if cached is not None and cached.status in {"completed", "failed"}:
            return cached
        loaded = self._load_from_disk(job_id)
        if loaded is not None:
            return loaded
        return cached

    def delete(self, job_id: str) -> None:
        self.jobs.pop(job_id, None)
        path = self._job_path(job_id)
        if path.exists():
            path.unlink(missing_ok=True)

    async def run(
        self,
        job: Job,
        operation,
        payload: Any,
        options: dict[str, Any] | None = None,
    ) -> None:
        import time

        job.status = "processing"
        job.progress = 10
        self._save(job)
        started = time.perf_counter()
        monitor = get_monitor(self.settings)
        orchestrator = get_orchestrator(self.settings)
        try:
            result = await orchestrator.execute(job.tool, operation, payload, options=options)
            results = result if isinstance(result, list) else [result]
            job.progress = 85
            for index, item in enumerate(results):
                key = f"jobs/{job.id}/result-{index}"
                self.storage.put(key, _bytes(item.content))
                job.result_keys.append(key)
                job.result_names.append(item.filename)
                job.result_types.append(item.media_type)
                job.result_sizes.append(len(item.content))
                if getattr(item, "metadata", None):
                    job.metadata.update(item.metadata)
            job.progress = 100
            job.status = "completed"
            self._save(job)
            monitor.record(
                "pdf_tool",
                job.tool,
                "completed",
                duration_ms=(time.perf_counter() - started) * 1000.0,
                input_bytes=job.original_bytes,
                output_bytes=sum(job.result_sizes),
                correlation_id=job.id,
                metadata=job.metadata or None,
            )
        except (PdfOperationError, ValueError) as exc:
            job.status = "failed"
            job.error = str(exc)
            self._save(job)
            monitor.record(
                "pdf_tool",
                job.tool,
                "failed",
                duration_ms=(time.perf_counter() - started) * 1000.0,
                input_bytes=job.original_bytes,
                correlation_id=job.id,
                detail=str(exc),
            )
        except Exception as exc:
            job.status = "failed"
            job.error = "The document could not be processed"
            self._save(job)
            monitor.record(
                "pdf_tool",
                job.tool,
                "error",
                duration_ms=(time.perf_counter() - started) * 1000.0,
                input_bytes=job.original_bytes,
                correlation_id=job.id,
                detail=str(exc),
            )

    def response(self, job: Job) -> dict[str, Any]:
        return asdict(job) | {
            "result_count": len(job.result_keys),
            "result_bytes": sum(job.result_sizes),
            "download_url": f"/api/v1/jobs/{job.id}/result" if job.status == "completed" else None,
            "item_urls": [f"/api/v1/jobs/{job.id}/result/{i}" for i in range(len(job.result_keys))] if job.status == "completed" else [],
        }

    def cleanup_expired(self) -> int:
        now = datetime.now(timezone.utc)
        removed = 0
        for job_id, job in list(self.jobs.items()):
            if job.expires_at and datetime.fromisoformat(job.expires_at) <= now:
                for key in job.result_keys:
                    self.storage.delete(key)
                self.delete(job_id)
                removed += 1
        for path in self.jobs_dir.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                exp = data.get("expires_at")
                if exp and datetime.fromisoformat(exp) <= now:
                    for key in data.get("result_keys", []):
                        self.storage.delete(key)
                    path.unlink(missing_ok=True)
                    self.jobs.pop(data.get("id", ""), None)
                    removed += 1
            except Exception:
                continue
        return removed


def _bytes(value: bytes) -> Any:
    import io

    return io.BytesIO(value)
