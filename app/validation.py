"""File, settings, malware-hook, and output-integrity validation utilities."""

from __future__ import annotations

import io
import logging
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Any

import pymupdf as fitz
from fastapi import HTTPException

from .config import Settings

logger = logging.getLogger(__name__)

# Matches NULL bytes, XML 1.0 illegal C0 control characters (preserving \t, \n, \r),
# lone UTF-16 surrogates, and Unicode non-characters \ufffe / \uffff.
_INVALID_XML_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_INVALID_SHEET_TITLE_RE = re.compile(r"[\\/?*\[\]:]+")


def sanitize_xml_text(value: Any) -> str:
    """Strip NULL bytes and XML-incompatible control chars while preserving valid Unicode."""
    if value is None:
        return ""
    text = value if isinstance(value, str) else str(value)
    if not text:
        return ""
    return _INVALID_XML_RE.sub("", text)


def sanitize_sheet_title(title: str, fallback: str = "Sheet") -> str:
    """Produce a safe, XML-compatible Excel sheet name (<= 31 chars)."""
    cleaned = _INVALID_SHEET_TITLE_RE.sub(" ", sanitize_xml_text(title)).strip(" '")
    cleaned = re.sub(r"\s+", " ", cleaned)[:31].strip()
    return cleaned or fallback

# Allowed extensions per tool category
TOOL_ALLOWED_EXTENSIONS: dict[str, set[str]] = {
    "merge": {".pdf"},
    "split": {".pdf"},
    "organize": {".pdf"},
    "rotate": {".pdf"},
    "compress": {".pdf"},
    "pdf-to-word": {".pdf"},
    "pdf-to-excel": {".pdf"},
    "pdf-to-powerpoint": {".pdf"},
    "pdf-to-jpg": {".pdf"},
    "images-to-pdf": {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp"},
    "word-to-pdf": {".doc", ".docx", ".odt", ".rtf"},
    "excel-to-pdf": {".xls", ".xlsx", ".ods"},
    "powerpoint-to-pdf": {".ppt", ".pptx", ".odp"},
    "html-to-pdf": {".html", ".htm"},
    "pdf-to-pdfa": {".pdf"},
    "edit": {".pdf"},
    "watermark": {".pdf"},
    "page-numbers": {".pdf"},
    "sign": {".pdf"},
    "protect": {".pdf"},
    "unlock": {".pdf"},
    "ocr": {".pdf"},
    "redact": {".pdf"},
    "compare": {".pdf"},
    "repair": {".pdf"},
    "extract-text": {".pdf"},
    "metadata": {".pdf"},
    "extract-images": {".pdf"},
}

OOXML_EXTENSIONS = {".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp"}
LEGACY_OLE_EXTENSIONS = {".doc", ".xls", ".ppt"}


def validate_file_signature(data: bytes, filename: str, tool: str) -> str:
    """Validate extension, magic bytes, PDF page limits, and optional malware scan."""
    ext = Path(filename or "").suffix.lower()
    allowed = TOOL_ALLOWED_EXTENSIONS.get(tool)
    if allowed and ext not in allowed:
        raise ValueError(
            f"Unsupported file type '{ext or 'unknown'}' for {tool}. Allowed: {', '.join(sorted(allowed))}"
        )

    if not data:
        raise ValueError("Uploaded file is empty")

    if ext == ".pdf":
        if not data[:32].lstrip().startswith(b"%PDF-"):
            raise ValueError("File signature does not match a valid PDF document")
    elif ext in OOXML_EXTENSIONS:
        if not data.startswith(b"PK\x03\x04"):
            raise ValueError(f"File signature does not match a valid {ext.upper()} archive")
    elif ext in LEGACY_OLE_EXTENSIONS:
        # Legacy Office binary OLE2 header or RTF fallback
        if not (data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1") or data[:16].lstrip().startswith(b"{\\rtf")):
            raise ValueError(f"File signature does not match a valid {ext.upper()} document")
    elif ext == ".rtf":
        if not data[:32].lstrip().startswith(b"{\\rtf"):
            raise ValueError("File signature does not match an RTF document")
    elif ext == ".png":
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("File signature does not match PNG image")
    elif ext in {".jpg", ".jpeg"}:
        if not data.startswith(b"\xff\xd8\xff"):
            raise ValueError("File signature does not match JPEG image")
    elif ext == ".webp":
        if not (data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
            raise ValueError("File signature does not match WebP image")
    elif ext in {".tif", ".tiff"}:
        if not (data.startswith(b"II*\x00") or data.startswith(b"MM\x00*")):
            raise ValueError("File signature does not match TIFF image")
    elif ext in {".html", ".htm"}:
        sample = data[:4096].lstrip()
        if b"\x00" in sample[:512]:
            raise ValueError("HTML file appears to contain binary content")

    return ext


def validate_pdf_constraints(data: bytes, settings: Settings, tool: str) -> int | None:
    """Ensure uploaded PDF is structurally readable and within configured page limits."""
    try:
        with fitz.open(stream=data, filetype="pdf") as doc:
            if doc.needs_pass and tool not in {"unlock", "inspect", "metadata"}:
                raise ValueError("PDF is password-protected; unlock it before converting")
            if doc.page_count > settings.max_pdf_pages:
                raise ValueError(
                    f"PDF has {doc.page_count} pages, exceeding maximum limit of {settings.max_pdf_pages}"
                )
            return doc.page_count
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("Corrupted or unreadable PDF document") from exc


def scan_malware_if_enabled(data: bytes, settings: Settings) -> None:
    """Run ClamAV scan (`clamdscan` / `clamscan`) when enabled via configuration."""
    if not settings.clamav_enabled:
        return
    scanner = shutil.which("clamdscan") or shutil.which("clamscan")
    if not scanner:
        logger.warning("ClamAV scanning is enabled but neither clamdscan nor clamscan was found")
        return
    with tempfile.NamedTemporaryFile(delete=True) as tmp:
        tmp.write(data)
        tmp.flush()
        proc = subprocess.run([scanner, "--no-summary", tmp.name], capture_output=True, text=True, timeout=60, check=False)
        if proc.returncode == 1:
            raise ValueError("File rejected by malware scanner")
        if proc.returncode not in (0,):
            logger.warning("ClamAV returned exit code %s: %s", proc.returncode, proc.stderr.strip())


def validate_conversion_settings(tool: str, options: dict[str, Any]) -> None:
    """Validate numerical and enum settings before dispatching conversion workers."""
    dpi = int(options.get("dpi", 150) or 150)
    if not 36 <= dpi <= 600:
        raise ValueError("DPI must be between 36 and 600")
    img_quality = int(options.get("image_quality", 88) or 88)
    if not 10 <= img_quality <= 100:
        raise ValueError("Image quality must be between 10 and 100")
    margin = float(options.get("margin", 24) or 24)
    if not 0 <= margin <= 144:
        raise ValueError("Margin must be between 0 and 144 points")
    if tool == "pdf-to-pdfa":
        lvl = str(options.get("pdfa_level", "2b") or "2b").lower()
        if lvl not in {"1b", "2b", "3b"}:
            raise ValueError("PDF/A level must be 1b, 2b, or 3b")
    if tool == "pdf-to-word":
        mode = str(options.get("conversion_mode", "advanced") or "advanced").lower()
        if mode not in {"advanced", "layout", "editable", "ocr", "visual", "visual_replica"}:
            raise ValueError("Invalid PDF to Word conversion mode")


def verify_output_integrity(content: bytes, filename: str, media_type: str) -> None:
    """Verify conversion output is non-empty and structurally valid before returning success."""
    if not content:
        raise ValueError("Conversion produced an empty output file")

    ext = Path(filename).suffix.lower()
    if ext == ".pdf" or "pdf" in media_type:
        try:
            with fitz.open(stream=content, filetype="pdf") as doc:
                if doc.page_count < 1:
                    raise ValueError("Generated PDF contains zero pages")
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("Generated PDF failed structural integrity verification") from exc
    elif ext == ".docx":
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as zf:
                if "word/document.xml" not in zf.namelist():
                    raise ValueError("Generated DOCX is missing word/document.xml")
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("Generated DOCX failed archive integrity verification") from exc
    elif ext == ".xlsx":
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as zf:
                if not any(n.startswith("xl/worksheets/") for n in zf.namelist()):
                    raise ValueError("Generated XLSX contains no worksheets")
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("Generated XLSX failed archive integrity verification") from exc
    elif ext == ".pptx":
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as zf:
                if not any(n.startswith("ppt/slides/") for n in zf.namelist()):
                    raise ValueError("Generated PPTX contains no slides")
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("Generated PPTX failed archive integrity verification") from exc
    elif ext in {".jpg", ".jpeg", ".png", ".webp"}:
        try:
            from PIL import Image

            with Image.open(io.BytesIO(content)) as im:
                im.verify()
        except Exception as exc:
            raise ValueError("Generated image failed integrity verification") from exc


def enforce_http_upload_validation(data: bytes, filename: str, tool: str, settings: Settings) -> int | None:
    """HTTP-friendly wrapper raising HTTPException 400 on validation errors."""
    try:
        ext = validate_file_signature(data, filename, tool)
        scan_malware_if_enabled(data, settings)
        if ext == ".pdf":
            return validate_pdf_constraints(data, settings, tool)
        return None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
