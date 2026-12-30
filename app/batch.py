"""Stateless UUID-based batch conversion orchestrator and chunked upload manager."""

from __future__ import annotations

import asyncio
import csv
import hashlib
import hmac
import io
import json
import secrets
import shutil
import time
import uuid
import zipfile
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from .config import Settings
from .monitoring import get_monitor
from .orchestrator import get_orchestrator
from .pdf_ops import PdfOperationError, PdfResult
from .storage import Storage
from .validation import (
    scan_malware_if_enabled,
    validate_conversion_settings,
    validate_file_signature,
    validate_pdf_constraints,
)


@dataclass
class BatchItemRecord:
    task_id: str
    filename: str
    size_bytes: int
    status: str = "queued"  # queued | processing | completed | failed | cancelled
    progress: int = 0
    error: str | None = None
    input_key: str = ""
    result_keys: list[str] = field(default_factory=list)
    result_names: list[str] = field(default_factory=list)
    result_types: list[str] = field(default_factory=list)
    result_sizes: list[int] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    duration_ms: float = 0.0
    attempts: int = 0


@dataclass
class BatchRecord:
    batch_id: str
    tool: str
    tenant_id: str = "public"
    status: str = "queued"  # queued | processing | completed | partial | failed | cancelled
    options: dict[str, Any] = field(default_factory=dict)
    items: list[BatchItemRecord] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    expires_at: str = ""
    total_bytes: int = 0

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "BatchRecord":
        items = [BatchItemRecord(**item) for item in raw.get("items", [])]
        data = dict(raw)
        data["items"] = items
        return cls(**data)


@dataclass
class ChunkSession:
    upload_id: str
    tenant_id: str
    tool: str
    filename: str
    total_size: int
    total_chunks: int
    received_chunks: list[int] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    finalized_key: str | None = None


class BatchManager:
    """Stateless ephemeral batch coordinator using Redis (TTL) + Storage + disk manifest."""

    def __init__(self, storage: Storage, settings: Settings):
        self.storage = storage
        self.settings = settings
        self.batches_dir: Path = Path(settings.data_dir) / "batches"
        self.chunks_dir: Path = Path(settings.data_dir) / "chunks"
        self.batches_dir.mkdir(parents=True, exist_ok=True)
        self.chunks_dir.mkdir(parents=True, exist_ok=True)
        self._batches: dict[str, BatchRecord] = {}
        self._lock = asyncio.Lock()
        self._active_tasks: dict[str, list[asyncio.Task[Any]]] = {}
        self._redis = None

        redis_url = (settings.redis_url or "").strip()
        if not redis_url:
            try:
                from .ai.config import get_ai_settings

                redis_url = (get_ai_settings().redis_url or "").strip()
            except Exception:
                redis_url = ""
        if redis_url:
            try:
                import redis.asyncio as aioredis

                self._redis = aioredis.from_url(redis_url, decode_responses=True, max_connections=50)
            except Exception:
                self._redis = None

    def _safe_id(self, value: str) -> str:
        return "".join(ch for ch in (value or "") if ch.isalnum() or ch in ("-", "_"))[:80]

    def _batch_path(self, batch_id: str) -> Path:
        return self.batches_dir / f"{self._safe_id(batch_id)}.json"

    def _chunk_dir(self, upload_id: str) -> Path:
        return self.chunks_dir / self._safe_id(upload_id)

    async def _save_batch(self, batch: BatchRecord) -> None:
        self._recompute_status(batch)
        payload = json.dumps(asdict(batch))
        if self._redis is not None:
            try:
                await self._redis.setex(
                    f"paperforge:batch:{batch.batch_id}",
                    self.settings.batch_ttl_seconds,
                    payload,
                )
            except Exception:
                pass
        path = self._batch_path(batch.batch_id)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(payload, encoding="utf-8")
        tmp.replace(path)
        self._batches[batch.batch_id] = batch

    async def get_batch(self, batch_id: str, tenant_id: str | None = None) -> BatchRecord | None:
        safe_id = self._safe_id(batch_id)
        if not safe_id:
            return None
        cached = self._batches.get(safe_id)
        rec = cached
        # In multi-worker deployments, another worker may update batch progress or retry items
        # in Redis/disk. Always refresh non-settled cached batches (and honor newer snapshots).
        needs_refresh = cached is None or cached.status in {"queued", "processing", "partial", "failed"}
        if needs_refresh and self._redis is not None:
            try:
                raw = await self._redis.get(f"paperforge:batch:{safe_id}")
                if raw:
                    rec = BatchRecord.from_dict(json.loads(raw))
                    self._batches[safe_id] = rec
                    needs_refresh = False
            except Exception:
                pass
        if needs_refresh:
            path = self._batch_path(safe_id)
            if path.is_file():
                try:
                    rec = BatchRecord.from_dict(json.loads(path.read_text(encoding="utf-8")))
                    self._batches[safe_id] = rec
                except Exception:
                    rec = cached
        if rec is None:
            return None
        if tenant_id and rec.tenant_id != "public" and rec.tenant_id != tenant_id:
            return None
        if rec.expires_at and datetime.fromisoformat(rec.expires_at) <= datetime.now(timezone.utc):
            self._delete_batch_files(rec)
            return None
        return rec

    def _recompute_status(self, batch: BatchRecord) -> None:
        if not batch.items:
            batch.status = "completed"
            return
        statuses = [it.status for it in batch.items]
        if any(s in {"queued", "processing"} for s in statuses):
            batch.status = "processing" if any(s == "processing" for s in statuses) else "queued"
            return
        if all(s == "cancelled" for s in statuses):
            batch.status = "cancelled"
        elif all(s == "completed" for s in statuses):
            batch.status = "completed"
        elif any(s == "completed" for s in statuses):
            batch.status = "partial"
        else:
            batch.status = "failed"

    def sign_download_token(self, batch_id: str, task_id: str, tenant_id: str) -> str:
        exp = int(time.time()) + self.settings.download_token_ttl_seconds
        msg = f"{batch_id}:{task_id}:{tenant_id}:{exp}".encode("utf-8")
        sig = hmac.new(self.settings.download_signing_secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
        return f"{exp}.{sig}"

    def verify_download_token(self, batch_id: str, task_id: str, tenant_id: str, token: str | None) -> bool:
        if not token or "." not in token:
            return False
        exp_str, sig = token.split(".", 1)
        if not exp_str.isdigit() or int(exp_str) < int(time.time()):
            return False
        msg = f"{batch_id}:{task_id}:{tenant_id}:{exp_str}".encode("utf-8")
        expected = hmac.new(self.settings.download_signing_secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
        return hmac.compare_digest(sig, expected)

    def serialize_batch(self, batch: BatchRecord) -> dict[str, Any]:
        total = len(batch.items)
        completed = sum(1 for it in batch.items if it.status == "completed")
        failed = sum(1 for it in batch.items if it.status == "failed")
        cancelled = sum(1 for it in batch.items if it.status == "cancelled")
        processing = sum(1 for it in batch.items if it.status == "processing")
        queued = sum(1 for it in batch.items if it.status == "queued")
        overall_progress = int(sum(it.progress for it in batch.items) / total) if total else 100

        items_out = []
        for it in batch.items:
            dt = self.sign_download_token(batch.batch_id, it.task_id, batch.tenant_id)
            item_dict = asdict(it)
            item_dict.pop("input_key", None)
            item_dict["download_url"] = (
                f"/api/v1/batches/{batch.batch_id}/items/{it.task_id}/result?dt={dt}"
                if it.status == "completed" and it.result_keys
                else None
            )
            item_dict["item_urls"] = (
                [
                    f"/api/v1/batches/{batch.batch_id}/items/{it.task_id}/result?index={idx}&dt={dt}"
                    for idx in range(len(it.result_keys))
                ]
                if it.status == "completed"
                else []
            )
            previewable_exts = {
                ".pdf", ".docx", ".xlsx", ".pptx",
                ".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp",
                ".zip", ".txt", ".csv", ".md", ".json",
            }
            item_dict["preview_url"] = (
                f"/api/v1/batches/{batch.batch_id}/items/{it.task_id}/preview?dt={dt}"
                if it.status == "completed"
                and it.result_names
                and Path(it.result_names[0]).suffix.lower() in previewable_exts
                else None
            )
            items_out.append(item_dict)

        zip_dt = self.sign_download_token(batch.batch_id, "__zip__", batch.tenant_id)
        return {
            "batch_id": batch.batch_id,
            "tool": batch.tool,
            "tenant_id": batch.tenant_id,
            "status": batch.status,
            "progress": overall_progress,
            "total_files": total,
            "completed_files": completed,
            "failed_files": failed,
            "cancelled_files": cancelled,
            "processing_files": processing,
            "queued_files": queued,
            "total_bytes": batch.total_bytes,
            "output_bytes": sum(sum(it.result_sizes) for it in batch.items if it.status == "completed"),
            "created_at": batch.created_at,
            "expires_at": batch.expires_at,
            "zip_download_url": f"/api/v1/batches/{batch.batch_id}/zip?dt={zip_dt}" if completed > 0 else None,
            "report_download_url": f"/api/v1/batches/{batch.batch_id}/report?format=csv&dt={zip_dt}" if (failed > 0 or total > 0) else None,
            "items": items_out,
        }

    # --- Chunked upload lifecycle ---

    def init_chunk_upload(
        self, *, tenant_id: str, tool: str, filename: str, total_size: int, total_chunks: int
    ) -> ChunkSession:
        if total_size <= 0 or total_size > self.settings.max_upload_bytes:
            raise ValueError(f"File size must be between 1 byte and {self.settings.max_upload_bytes // (1024 * 1024)} MB")
        if total_chunks < 1 or total_chunks > 200:
            raise ValueError("Invalid chunk count")
        upload_id = str(uuid.uuid4())
        session = ChunkSession(
            upload_id=upload_id,
            tenant_id=tenant_id,
            tool=tool,
            filename=Path(filename or "upload.bin").name,
            total_size=total_size,
            total_chunks=total_chunks,
        )
        cdir = self._chunk_dir(upload_id)
        cdir.mkdir(parents=True, exist_ok=True)
        (cdir / "manifest.json").write_text(json.dumps(asdict(session)), encoding="utf-8")
        return session

    def save_chunk(self, upload_id: str, chunk_index: int, data: bytes, tenant_id: str) -> ChunkSession:
        cdir = self._chunk_dir(upload_id)
        manifest_path = cdir / "manifest.json"
        if not manifest_path.is_file():
            raise ValueError("Chunk upload session not found or expired")
        session = ChunkSession(**json.loads(manifest_path.read_text(encoding="utf-8")))
        if session.tenant_id != tenant_id:
            raise ValueError("Tenant mismatch for upload session")
        if chunk_index < 0 or chunk_index >= session.total_chunks:
            raise ValueError("Chunk index out of bounds")
        if len(data) > self.settings.chunk_size_bytes * 2:
            raise ValueError("Chunk exceeds maximum allowed chunk size")
        (cdir / f"chunk_{chunk_index:05d}.part").write_bytes(data)
        if chunk_index not in session.received_chunks:
            session.received_chunks.append(chunk_index)
            session.received_chunks.sort()
        manifest_path.write_text(json.dumps(asdict(session)), encoding="utf-8")
        return session

    def finalize_chunk_upload(self, upload_id: str, tenant_id: str) -> tuple[str, str, bytes]:
        cdir = self._chunk_dir(upload_id)
        manifest_path = cdir / "manifest.json"
        if not manifest_path.is_file():
            raise ValueError("Chunk upload session not found or expired")
        session = ChunkSession(**json.loads(manifest_path.read_text(encoding="utf-8")))
        if session.tenant_id != tenant_id:
            raise ValueError("Tenant mismatch for upload session")
        if len(session.received_chunks) < session.total_chunks:
            raise ValueError(f"Missing chunks ({len(session.received_chunks)}/{session.total_chunks})")

        assembled = io.BytesIO()
        for idx in range(session.total_chunks):
            part_path = cdir / f"chunk_{idx:05d}.part"
            if not part_path.is_file():
                raise ValueError(f"Missing chunk {idx}")
            assembled.write(part_path.read_bytes())
        raw = assembled.getvalue()
        if len(raw) > self.settings.max_upload_bytes:
            raise ValueError("Assembled file exceeds upload limit")

        validate_file_signature(raw, session.filename, session.tool)
        scan_malware_if_enabled(raw, self.settings)
        if Path(session.filename).suffix.lower() == ".pdf":
            validate_pdf_constraints(raw, self.settings, session.tool)

        staged_key = f"staged/{self._safe_id(tenant_id)}/{session.upload_id}/{Path(session.filename).name}"
        self.storage.put(staged_key, io.BytesIO(raw))
        shutil.rmtree(cdir, ignore_errors=True)
        return staged_key, session.filename, raw

    # --- Batch execution ---

    async def create_and_start_batch(
        self,
        *,
        tool: str,
        tenant_id: str,
        files: list[tuple[str, bytes]],
        options: dict[str, Any],
        operation_factory: Callable[[str, bytes, dict[str, Any]], Callable[[Any], Any]],
    ) -> BatchRecord:
        if len(files) > self.settings.max_batch_files:
            raise ValueError(f"Batch exceeds maximum allowed files ({len(files)} > {self.settings.max_batch_files})")
        total_bytes = sum(len(d) for _, d in files)
        if total_bytes > self.settings.max_batch_bytes:
            raise ValueError("Total batch upload size exceeds configured limit")

        validate_conversion_settings(tool, options)
        batch_id = str(uuid.uuid4())
        expires_at = (datetime.now(timezone.utc) + timedelta(seconds=self.settings.batch_ttl_seconds)).isoformat()
        batch = BatchRecord(
            batch_id=batch_id,
            tool=tool,
            tenant_id=tenant_id or "public",
            options=options,
            expires_at=expires_at,
            total_bytes=total_bytes,
        )

        # Validate & store each file independently: invalid files fail at item level without aborting valid siblings
        valid_items: list[tuple[BatchItemRecord, bytes]] = []
        for idx, (fname, data) in enumerate(files, 1):
            clean_name = Path(fname or f"file-{idx}").name
            task_id = f"{batch_id[:8]}-{idx:03d}-{secrets.token_hex(3)}"
            item = BatchItemRecord(task_id=task_id, filename=clean_name, size_bytes=len(data))
            try:
                ext = validate_file_signature(data, clean_name, tool)
                scan_malware_if_enabled(data, self.settings)
                if ext == ".pdf":
                    validate_pdf_constraints(data, self.settings, tool)
                in_key = f"batches/{batch_id}/inputs/{task_id}/{clean_name}"
                self.storage.put(in_key, io.BytesIO(data))
                item.input_key = in_key
                valid_items.append((item, data))
            except ValueError as exc:
                item.status = "failed"
                item.progress = 100
                item.error = str(exc)
            batch.items.append(item)

        async with self._lock:
            await self._save_batch(batch)

        if valid_items:
            tasks = [
                asyncio.create_task(self._process_item(batch, item, data, operation_factory))
                for item, data in valid_items
            ]
            self._active_tasks[batch_id] = tasks

        return batch

    async def _process_item(
        self,
        batch: BatchRecord,
        item: BatchItemRecord,
        data: bytes,
        operation_factory: Callable[[str, bytes, dict[str, Any]], Callable[[Any], Any]],
    ) -> None:
        if item.status == "cancelled":
            return
        orchestrator = get_orchestrator(self.settings)
        monitor = get_monitor(self.settings)
        started = time.perf_counter()

        async with self._lock:
            if item.status == "cancelled":
                return
            item.status = "processing"
            item.progress = 15
            item.attempts += 1
            item.error = None
            await self._save_batch(batch)

        try:
            op = operation_factory(item.filename, data, batch.options)
            result = await orchestrator.execute(batch.tool, op, None, options=batch.options)
            results: list[PdfResult] = result if isinstance(result, list) else [result]
            stem = Path(item.filename).stem or "document"

            async with self._lock:
                if item.status == "cancelled":
                    return
                item.progress = 85
                item.result_keys.clear()
                item.result_names.clear()
                item.result_types.clear()
                item.result_sizes.clear()
                for res_idx, res_item in enumerate(results):
                    ext = Path(res_item.filename).suffix or ".bin"
                    out_name = f"{stem}-{res_item.filename}" if len(results) > 1 else f"{stem}{ext}"
                    out_key = f"batches/{batch.batch_id}/outputs/{item.task_id}/result-{res_idx}-{out_name}"
                    self.storage.put(out_key, io.BytesIO(res_item.content))
                    item.result_keys.append(out_key)
                    item.result_names.append(out_name)
                    item.result_types.append(res_item.media_type)
                    item.result_sizes.append(len(res_item.content))
                    if getattr(res_item, "metadata", None):
                        item.metadata.update(res_item.metadata)

                item.progress = 100
                item.status = "completed"
                item.duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
                await self._save_batch(batch)

            monitor.record(
                "batch_item",
                batch.tool,
                "completed",
                duration_ms=item.duration_ms,
                input_bytes=item.size_bytes,
                output_bytes=sum(item.result_sizes),
                correlation_id=f"{batch.batch_id}:{item.task_id}",
                metadata=item.metadata or None,
            )
        except (PdfOperationError, ValueError, TimeoutError) as exc:
            async with self._lock:
                item.status = "failed"
                item.progress = 100
                item.error = str(exc)
                item.duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
                await self._save_batch(batch)
            monitor.record(
                "batch_item",
                batch.tool,
                "failed",
                duration_ms=item.duration_ms,
                input_bytes=item.size_bytes,
                correlation_id=f"{batch.batch_id}:{item.task_id}",
                detail=str(exc),
            )
        except Exception as exc:
            async with self._lock:
                item.status = "failed"
                item.progress = 100
                item.error = "Document conversion failed unexpectedly"
                item.duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
                await self._save_batch(batch)
            monitor.record(
                "batch_item",
                batch.tool,
                "error",
                duration_ms=item.duration_ms,
                input_bytes=item.size_bytes,
                correlation_id=f"{batch.batch_id}:{item.task_id}",
                detail=str(exc),
            )

    async def retry_failed(
        self,
        batch_id: str,
        tenant_id: str,
        operation_factory: Callable[[str, bytes, dict[str, Any]], Callable[[Any], Any]],
        task_id: str | None = None,
    ) -> BatchRecord | None:
        batch = await self.get_batch(batch_id, tenant_id)
        if not batch:
            return None
        retry_targets: list[tuple[BatchItemRecord, bytes]] = []
        async with self._lock:
            for item in batch.items:
                if task_id and item.task_id != task_id:
                    continue
                if item.status in {"failed", "cancelled"} and item.input_key and self.storage.exists(item.input_key):
                    with self.storage.open(item.input_key) as stream:
                        raw = stream.read()
                    item.status = "queued"
                    item.progress = 0
                    item.error = None
                    retry_targets.append((item, raw))
            if retry_targets:
                await self._save_batch(batch)
        if retry_targets:
            tasks = [
                asyncio.create_task(self._process_item(batch, item, raw, operation_factory))
                for item, raw in retry_targets
            ]
            self._active_tasks.setdefault(batch_id, []).extend(tasks)
        return batch

    async def cancel_batch(self, batch_id: str, tenant_id: str, task_id: str | None = None) -> BatchRecord | None:
        batch = await self.get_batch(batch_id, tenant_id)
        if not batch:
            return None
        async with self._lock:
            for item in batch.items:
                if task_id and item.task_id != task_id:
                    continue
                if item.status in {"queued"}:
                    item.status = "cancelled"
                    item.progress = 100
                    item.error = "Cancelled by user"
            await self._save_batch(batch)
        return batch

    def build_success_zip(self, batch: BatchRecord) -> bytes:
        buf = io.BytesIO()
        seen_names: dict[str, int] = {}
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for item in batch.items:
                if item.status != "completed":
                    continue
                for key, name in zip(item.result_keys, item.result_names):
                    if not self.storage.exists(key):
                        continue
                    arc_name = name
                    if arc_name in seen_names:
                        seen_names[arc_name] += 1
                        p = Path(arc_name)
                        arc_name = f"{p.stem}-{seen_names[arc_name]}{p.suffix}"
                    else:
                        seen_names[arc_name] = 1
                    with self.storage.open(key) as s:
                        zf.writestr(arc_name, s.read())
        return buf.getvalue()

    def build_report(self, batch: BatchRecord, fmt: str = "csv") -> tuple[bytes, str, str]:
        if fmt.lower() == "json":
            payload = {
                "batch_id": batch.batch_id,
                "tool": batch.tool,
                "status": batch.status,
                "items": [
                    {
                        "task_id": it.task_id,
                        "filename": it.filename,
                        "status": it.status,
                        "error": it.error,
                        "size_bytes": it.size_bytes,
                        "output_names": it.result_names,
                        "duration_ms": it.duration_ms,
                    }
                    for it in batch.items
                ],
            }
            return json.dumps(payload, indent=2).encode("utf-8"), f"batch-{batch.batch_id[:8]}-report.json", "application/json"

        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(["task_id", "filename", "status", "size_bytes", "output_files", "duration_ms", "error"])
        for it in batch.items:
            writer.writerow([
                it.task_id,
                it.filename,
                it.status,
                it.size_bytes,
                "; ".join(it.result_names),
                it.duration_ms,
                it.error or "",
            ])
        return out.getvalue().encode("utf-8"), f"batch-{batch.batch_id[:8]}-report.csv", "text/csv; charset=utf-8"

    def _delete_batch_files(self, batch: BatchRecord) -> None:
        for item in batch.items:
            if item.input_key:
                try:
                    self.storage.delete(item.input_key)
                except Exception:
                    pass
            for key in item.result_keys:
                try:
                    self.storage.delete(key)
                except Exception:
                    pass
        self._batches.pop(batch.batch_id, None)
        path = self._batch_path(batch.batch_id)
        if path.exists():
            path.unlink(missing_ok=True)

    def cleanup_expired(self) -> int:
        now_dt = datetime.now(timezone.utc)
        now_ts = time.time()
        removed = 0
        for path in self.batches_dir.glob("*.json"):
            try:
                rec = BatchRecord.from_dict(json.loads(path.read_text(encoding="utf-8")))
                if rec.expires_at and datetime.fromisoformat(rec.expires_at) <= now_dt:
                    self._delete_batch_files(rec)
                    removed += 1
            except Exception:
                continue
        for cdir in self.chunks_dir.iterdir():
            if not cdir.is_dir():
                continue
            try:
                if now_ts - cdir.stat().st_mtime > self.settings.batch_ttl_seconds:
                    shutil.rmtree(cdir, ignore_errors=True)
                    removed += 1
            except Exception:
                continue
        return removed
