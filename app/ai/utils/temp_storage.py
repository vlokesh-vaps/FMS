from __future__ import annotations

import hashlib
import re
import secrets
import shutil
import time
from pathlib import Path

import pymupdf as fitz  # PyMuPDF
from fastapi import HTTPException, UploadFile

from ..config import AISettings

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".png", ".jpg", ".jpeg", ".tiff", ".tif"}


def safe_tenant_hash(mi_id: str) -> str:
    return hashlib.sha256(mi_id.encode("utf-8")).hexdigest()[:16]


def sanitize_filename(filename: str | None) -> tuple[str, str]:
    raw = Path(filename or "document.bin").name
    ext = Path(raw).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file extension '{ext}'. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
        )
    stem = re.sub(r"[^a-zA-Z0-9._-]+", "_", Path(raw).stem)[:48] or "doc"
    return f"{stem}_{secrets.token_hex(4)}{ext}", ext


def validate_magic_bytes(data: bytes, ext: str) -> None:
    if not data:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")
    if ext == ".pdf":
        if not data[:8].lstrip().startswith(b"%PDF-"):
            raise HTTPException(status_code=400, detail="File content does not match PDF signature")
    elif ext == ".docx":
        if not data.startswith(b"PK\x03\x04"):
            raise HTTPException(status_code=400, detail="File content does not match DOCX archive signature")
    elif ext == ".png":
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise HTTPException(status_code=400, detail="File content does not match PNG signature")
    elif ext in {".jpg", ".jpeg"}:
        if not data.startswith(b"\xff\xd8\xff"):
            raise HTTPException(status_code=400, detail="File content does not match JPEG signature")
    elif ext in {".tif", ".tiff"}:
        if not (data.startswith(b"II*\x00") or data.startswith(b"MM\x00*")):
            raise HTTPException(status_code=400, detail="File content does not match TIFF signature")


def validate_pdf_page_limit(data: bytes, max_pages: int) -> int:
    try:
        with fitz.open(stream=data, filetype="pdf") as doc:
            page_count = doc.page_count
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Corrupted or unreadable PDF document") from exc
    if page_count > max_pages:
        raise HTTPException(
            status_code=400,
            detail=f"PDF exceeds maximum allowed page limit ({page_count} > {max_pages})",
        )
    return page_count


async def read_validated_upload(file: UploadFile, settings: AISettings) -> tuple[bytes, str, str]:
    """Read upload with strict size cap, extension check, magic-byte check, and PDF page cap."""
    safe_name, ext = sanitize_filename(file.filename)
    data = await file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds maximum allowed size of {settings.max_upload_bytes // (1024 * 1024)} MB",
        )
    validate_magic_bytes(data, ext)
    if ext == ".pdf":
        validate_pdf_page_limit(data, settings.max_pdf_pages)
    return data, safe_name, ext


class TempJobWorkspace:
    """Isolated temporary directory for a single stateless job with guaranteed cleanup."""

    def __init__(self, settings: AISettings, mi_id: str, job_id: str):
        self.settings = settings
        self.tenant_dir = safe_tenant_hash(mi_id)
        self.job_id = re.sub(r"[^a-zA-Z0-9_-]", "", job_id)
        self.root = (settings.temp_dir.resolve() / self.tenant_dir / self.job_id).resolve()
        if settings.temp_dir.resolve() not in self.root.parents:
            raise ValueError("Path traversal detected in job workspace")
        self.input_dir = self.root / "input"
        self.output_dir = self.root / "output"

    def create(self) -> TempJobWorkspace:
        self.input_dir.mkdir(parents=True, exist_ok=True)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        return self

    def safe_path(self, subdir: str, filename: str) -> Path:
        base = self.input_dir if subdir == "input" else self.output_dir
        target = (base / Path(filename).name).resolve()
        if base.resolve() not in target.parents:
            raise ValueError("Path traversal detected")
        return target

    def write_input(self, filename: str, data: bytes) -> Path:
        path = self.safe_path("input", filename)
        path.write_bytes(data)
        return path

    def write_output(self, filename: str, data: bytes) -> Path:
        path = self.safe_path("output", filename)
        path.write_bytes(data)
        return path

    def cleanup(self) -> None:
        if self.root.exists():
            shutil.rmtree(self.root, ignore_errors=True)

    def __enter__(self) -> TempJobWorkspace:
        return self.create()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.cleanup()


def cleanup_expired_temp_dirs(settings: AISettings) -> int:
    """Remove any temporary job directories older than temp_retention_seconds."""
    root = settings.temp_dir.resolve()
    if not root.exists():
        return 0
    cutoff = time.time() - settings.temp_retention_seconds
    removed = 0
    for tenant_dir in root.iterdir():
        if not tenant_dir.is_dir():
            continue
        for job_dir in tenant_dir.iterdir():
            if not job_dir.is_dir():
                continue
            try:
                if job_dir.stat().st_mtime < cutoff:
                    shutil.rmtree(job_dir, ignore_errors=True)
                    removed += 1
            except OSError:
                continue
        try:
            if not any(tenant_dir.iterdir()):
                tenant_dir.rmdir()
        except OSError:
            pass
    return removed
