from __future__ import annotations

import asyncio
import io
import json
import re
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote
import warnings

try:
    from langchain_core._api import LangChainPendingDeprecationWarning

    warnings.filterwarnings("ignore", category=LangChainPendingDeprecationWarning)
except Exception:
    pass
warnings.filterwarnings("ignore", message=r".*allowed_objects.*")

from fastapi import BackgroundTasks, Body, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .ai.config import get_ai_settings
from .ai.router import ai_router
from .ai.utils.temp_storage import cleanup_expired_temp_dirs
from .batch import BatchManager
from .config import get_settings
from .conversions_advanced import (
    render_image_preview,
    render_pptx_preview,
    render_text_preview,
    render_xlsx_preview,
    render_zip_preview,
)
from .jobs import JobStore
from .monitoring import get_monitor
from .orchestrator import get_orchestrator
from .validation import enforce_http_upload_validation
from .advanced_ops import (
    compare, edit, get_runtime_capabilities, html_to_pdf, images_to_pdf, inspect_pdf, office_to_pdf, organize,
    page_numbers as add_page_numbers, pdf_to_docx, pdf_to_jpg, pdf_to_pdfa, pdf_to_pptx,
    pdf_to_xlsx, preview_edit_page, protect, redact, render_pdf_page, repair, unlock, watermark, ocr_pdf,
)
from .pdf_to_docx_advanced import render_docx_preview
from .pdf_ops import compress, extract_text, images_zip, merge, metadata, rotate, split
from .storage import build_storage

settings = get_settings()
storage = build_storage(settings)
jobs = JobStore(storage, settings)
batch_manager = BatchManager(storage, settings)
monitor = get_monitor(settings)


def _content_disposition(filename: str, inline: bool = False) -> str:
    """Build an RFC 5987 Content-Disposition header safe for spaces, parentheses, and Unicode."""
    disp = "inline" if inline else "attachment"
    clean = re.sub(r'[\r\n"]+', "_", Path(filename or "download").name).strip() or "download"
    ascii_fallback = clean.encode("ascii", "replace").decode("ascii").replace("?", "_")
    encoded = quote(clean, safe="()!#$&+-.^_`|~")
    return f'{disp}; filename="{ascii_fallback}"; filename*=UTF-8\'\'{encoded}'


def _resolve_tenant_id(request: Request) -> str:
    """Resolve isolated tenant ID from optional FMS JWT Bearer token or X-Tenant-ID header."""
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        token = auth.split(" ", 1)[1].strip()
        try:
            from .ai.security.auth import decode_fms_token

            ctx = decode_fms_token(token, get_ai_settings())
            if ctx.mi_id:
                return ctx.mi_id
        except Exception:
            pass
    hdr = (request.headers.get("x-tenant-id") or "").strip()
    if hdr:
        return "".join(ch for ch in hdr if ch.isalnum() or ch in ("-", "_"))[:48] or "public"
    return "public"


@asynccontextmanager
async def lifespan(_: FastAPI):
    ai_cfg = get_ai_settings()

    async def _periodic_temp_sweeper():
        while True:
            await asyncio.sleep(ai_cfg.temp_sweep_interval_seconds)
            jobs.cleanup_expired()
            batch_manager.cleanup_expired()
            cleanup_expired_temp_dirs(ai_cfg)

    sweeper_task = asyncio.create_task(_periodic_temp_sweeper())
    try:
        yield
    finally:
        sweeper_task.cancel()
        jobs.cleanup_expired()
        batch_manager.cleanup_expired()
        cleanup_expired_temp_dirs(ai_cfg)


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)

TOOLS = [
    {"id": "merge", "name": "Merge PDF", "description": "Combine PDFs in the order you choose.", "category": "Organize"},
    {"id": "split", "name": "Split PDF", "description": "Extract pages or split every page.", "category": "Organize"},
    {"id": "organize", "name": "Organize PDF", "description": "Reorder, rotate, and duplicate pages.", "category": "Organize"},
    {"id": "rotate", "name": "Rotate PDF", "description": "Rotate every page or selected pages.", "category": "Organize"},
    {"id": "compress", "name": "Compress PDF", "description": "Reduce file size safely.", "category": "Optimize"},
    {"id": "pdf-to-word", "name": "PDF to Word", "description": "Create an editable DOCX.", "category": "Convert"},
    {"id": "pdf-to-excel", "name": "PDF to Excel", "description": "Extract rows and columns.", "category": "Convert"},
    {"id": "pdf-to-powerpoint", "name": "PDF to PowerPoint", "description": "Create presentation slides.", "category": "Convert"},
    {"id": "pdf-to-jpg", "name": "PDF to JPG", "description": "Render pages as images.", "category": "Convert"},
    {"id": "images-to-pdf", "name": "Images to PDF", "description": "Turn JPG or PNG files into a PDF.", "category": "Convert"},
    {"id": "word-to-pdf", "name": "Word to PDF", "description": "Convert DOCX files to PDF.", "category": "Convert"},
    {"id": "excel-to-pdf", "name": "Excel to PDF", "description": "Convert XLSX files to PDF.", "category": "Convert"},
    {"id": "powerpoint-to-pdf", "name": "PowerPoint to PDF", "description": "Convert PPTX files to PDF.", "category": "Convert"},
    {"id": "html-to-pdf", "name": "HTML to PDF", "description": "Convert web pages or HTML files to PDF.", "category": "Convert"},
    {"id": "pdf-to-pdfa", "name": "PDF to PDF/A", "description": "Create archival ISO PDF/A documents.", "category": "Convert"},
    {"id": "edit", "name": "Edit PDF", "description": "Add text, highlights, lines, and images.", "category": "Edit"},
    {"id": "watermark", "name": "Watermark PDF", "description": "Stamp every page with text.", "category": "Edit"},
    {"id": "page-numbers", "name": "Page Numbers", "description": "Add numbering to every page.", "category": "Edit"},
    {"id": "sign", "name": "Sign PDF", "description": "Add an electronic signature.", "category": "Edit"},
    {"id": "protect", "name": "Protect PDF", "description": "Password-protect a document.", "category": "Security"},
    {"id": "unlock", "name": "Unlock PDF", "description": "Remove a password you know.", "category": "Security"},
    {"id": "ocr", "name": "OCR PDF", "description": "Make scanned pages searchable.", "category": "Advanced"},
    {"id": "redact", "name": "Redact PDF", "description": "Permanently remove sensitive areas.", "category": "Advanced"},
    {"id": "compare", "name": "Compare PDF", "description": "Find text changes between files.", "category": "Advanced"},
    {"id": "repair", "name": "Repair PDF", "description": "Rewrite recoverable PDF structures.", "category": "Advanced"},
    {"id": "extract-text", "name": "Extract Text", "description": "Download searchable PDF text.", "category": "Advanced"},
    {"id": "metadata", "name": "PDF Metadata", "description": "Inspect document properties.", "category": "Advanced"},
    {"id": "extract-images", "name": "Extract Images", "description": "Download embedded images.", "category": "Advanced"},
]


@app.get("/api/v1/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": settings.app_name}


@app.get("/api/v1/tools")
async def list_tools() -> list[dict[str, str]]:
    return TOOLS


@app.get("/api/v1/capabilities")
async def runtime_capabilities():
    return get_runtime_capabilities()


@app.get("/api/v1/orchestrator/queues")
async def orchestrator_queues():
    orch = get_orchestrator(settings)
    return {
        "queues": [
            {"name": q.name, "concurrency_limit": q.concurrency_limit, "active": q.active}
            for q in orch.status_snapshot()
        ],
        "limits": {
            "max_upload_bytes": settings.max_upload_bytes,
            "max_batch_files": settings.max_batch_files,
            "max_batch_bytes": settings.max_batch_bytes,
            "max_pdf_pages": settings.max_pdf_pages,
            "chunk_size_bytes": settings.chunk_size_bytes,
            "task_timeout_seconds": settings.task_timeout_seconds,
            "batch_ttl_seconds": settings.batch_ttl_seconds,
        },
    }


async def read_file(file: UploadFile) -> bytes:
    data = await file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise HTTPException(413, "The uploaded file is too large")
    return data


@app.post("/api/v1/tools/inspect")
async def inspect_uploaded_file(
    file: UploadFile = File(...),
    dpi: int = Form(96),
):
    data = await read_file(file)
    name = (file.filename or "").lower()
    if name.endswith(".xlsx"):
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        sheets = []
        for s in wb.worksheets:
            preview_rows = []
            for idx, row in enumerate(s.iter_rows(values_only=True)):
                if idx >= 8:
                    break
                preview_rows.append(["" if c is None else str(c)[:40] for c in row[:8]])
            sheets.append({"title": s.title, "preview": preview_rows})
        return {"file_type": "xlsx", "sheets": sheets}
    if name.endswith(".pptx"):
        from pptx import Presentation

        prs = Presentation(io.BytesIO(data))
        return {"file_type": "pptx", "slide_count": len(prs.slides)}
    if name.endswith(".docx"):
        from docx import Document

        doc = Document(io.BytesIO(data))
        return {"file_type": "docx", "paragraph_count": len(doc.paragraphs), "table_count": len(doc.tables)}
    return await asyncio.to_thread(inspect_pdf, data, dpi)


@app.post("/api/v1/tools/render-page")
async def render_single_page(
    file: UploadFile = File(...),
    page: int = Form(1),
    dpi: int = Form(150),
):
    data = await read_file(file)
    return await asyncio.to_thread(render_pdf_page, data, page, dpi)


@app.post("/api/v1/tools/edit/preview")
async def preview_edited_page(
    file: UploadFile = File(...),
    page: int = Form(1),
    dpi: int = Form(150),
    actions: str = Form("[]"),
    page_order: str = Form(""),
    rotations: str = Form(""),
):
    data = await read_file(file)
    try:
        parsed_actions = json.loads(actions or "[]")
        parsed_order = [int(x.strip()) for x in page_order.split(",") if x.strip()] if page_order else None
        parsed_rots = json.loads(rotations) if rotations else None
    except (json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(400, "Actions or page order must be valid") from exc
    return await asyncio.to_thread(preview_edit_page, data, parsed_actions, page, dpi, parsed_order, parsed_rots)


@app.post("/api/v1/tools/preview-docx")
async def preview_docx_upload(file: UploadFile = File(...)):
    data = await read_file(file)
    return await asyncio.to_thread(render_docx_preview, data)


@app.post("/api/v1/tools/{tool}/jobs", status_code=202)
async def create_job(
    tool: str,
    background_tasks: BackgroundTasks,
    files: list[UploadFile] = File(default=[]),
    ranges: str | None = Form(None),
    every_page: bool = Form(False),
    merge_ranges: bool = Form(False),
    degrees: int = Form(90),
    page_numbers: str | None = Form(None),
    per_page_rotations: str = Form(""),
    quality: str = Form("recommended"),
    target_dpi: int | None = Form(None),
    jpeg_quality: int | None = Form(None),
    strip_streams: bool = Form(True),
    password: str = Form(""),
    page_order: str = Form(""),
    rotations: str = Form(""),
    actions: str = Form(""),
    watermark_text: str = Form(""),
    watermark_opacity: float = Form(0.22),
    watermark_color: str = Form("#3b4d6b"),
    watermark_rotation: int = Form(45),
    watermark_position: str = Form("center"),
    watermark_font_size: int = Form(44),
    watermark_image: str = Form(""),
    redact_rectangles: str = Form(""),
    dpi: int = Form(150),
    image_format: str = Form("jpg"),
    image_quality: int = Form(88),
    jpg_mode: str = Form("pages"),
    page_size: str = Form("a4"),
    orientation: str = Form("portrait"),
    margin: float = Form(24),
    separate_pdfs: bool = Form(False),
    ocr_searchable: bool = Form(False),
    use_ocr: bool = Form(False),
    conversion_mode: str = Form("advanced"),
    preserve_diagrams: bool = Form(True),
    preserve_tables: bool = Form(True),
    preserve_images: bool = Form(True),
    preserve_layout: bool = Form(True),
    auto_ocr: bool = Form(True),
    roundtrip_qa: bool = Form(True),
    fix_formatting: bool = Form(True),
    compact_layout: bool = Form(True),
    ai_enhance: bool = Form(True),
    merge_sheets: bool = Form(False),
    pptx_mode: str = Form("hybrid"),
    html_content: str = Form(""),
    html_url: str = Form(""),
    pdfa_level: str = Form("2b"),
    flatten_annotations: bool = Form(True),
    sheet_names: str = Form(""),
    fit_columns: bool = Form(False),
    fit_page: bool = Form(False),
    slide_ranges: str | None = Form(None),
    start_number: int = Form(1),
    number_position: str = Form("bottom-center"),
    number_format: str = Form("1"),
    start_page: int = Form(1),
    end_page: int | None = Form(None),
    skip_first: bool = Form(False),
    font_family: str = Form("helv"),
    font_size: int = Form(10),
    font_color: str = Form("#374151"),
    opacity: float = Form(1.0),
    margin_x: float = Form(36),
    margin_y: float = Form(24),
    ocr_language: str = Form("eng"),
    ocr_engine: str = Form("auto"),
):
    batch_convert_tools = {
        "pdf-to-word",
        "pdf-to-excel",
        "pdf-to-powerpoint",
        "pdf-to-jpg",
        "word-to-pdf",
        "excel-to-pdf",
        "powerpoint-to-pdf",
        "html-to-pdf",
        "pdf-to-pdfa",
    }
    if tool not in {entry["id"] for entry in TOOLS}:
        raise HTTPException(404, "Unknown PDF tool")
    if tool in {"merge", "compare"} and len(files) < 2:
        raise HTTPException(400, "Upload at least two PDF files")
    if tool == "html-to-pdf" and not files and not html_content.strip() and not html_url.strip():
        raise HTTPException(400, "Upload an HTML file or provide HTML markup / URL")
    if tool != "html-to-pdf" and not files:
        raise HTTPException(400, "Upload at least one file")
    if tool not in ({"merge", "compare", "images-to-pdf"} | batch_convert_tools) and len(files) != 1:
        raise HTTPException(400, "This tool accepts one PDF file")
    contents = [await read_file(file) for file in files]
    named_contents = [(file.filename or f"file-{idx}", data) for idx, (file, data) in enumerate(zip(files, contents), 1)]
    for fname, data in named_contents:
        enforce_http_upload_validation(data, fname, tool, settings)
    orig_size = sum(len(c) for c in contents) or len(html_content.encode("utf-8"))
    job = await jobs.create(tool, original_bytes=orig_size)

    def _safe_stem(filename: str) -> str:
        raw = Path(filename).name
        stem = Path(raw).stem.strip()
        cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", stem)
        return cleaned or "document"

    def _run_batch(fn):
        from .pdf_ops import PdfResult

        results: list[PdfResult] = []
        for fname, data in named_contents:
            stem = _safe_stem(fname)
            out = fn(data)
            items = out if isinstance(out, list) else [out]
            for item in items:
                ext = Path(item.filename).suffix
                out_name = f"{stem}-{item.filename}" if len(items) > 1 else f"{stem}{ext}"
                results.append(PdfResult(item.content, out_name, item.media_type, metadata=item.metadata))
        return results[0] if len(results) == 1 else results

    if tool == "merge":
        operation, payload = merge, contents
    elif tool == "split":
        operation, payload = lambda data: split(data, ranges, every_page, merge_ranges), contents[0]
    elif tool == "rotate":
        parsed_per_page = json.loads(per_page_rotations) if per_page_rotations else None
        operation, payload = lambda data: rotate(data, degrees, page_numbers, parsed_per_page), contents[0]
    elif tool == "compress":
        operation, payload = (
            lambda data: compress(
                data,
                quality,
                target_dpi=target_dpi,
                jpeg_quality=jpeg_quality,
                strip_streams=strip_streams,
            ),
            contents[0],
        )
    elif tool == "organize":
        try:
            order = [int(item.strip()) for item in page_order.split(",") if item.strip()]
        except ValueError as exc:
            raise HTTPException(400, "Page order must be comma-separated numbers") from exc
        parsed_rots = json.loads(rotations) if rotations else None
        operation, payload = lambda data: organize(data, order, rotations=parsed_rots), contents[0]
    elif tool == "pdf-to-word":
        operation, payload = (
            lambda _: _run_batch(
                lambda data: pdf_to_docx(
                    data,
                    use_ocr=use_ocr,
                    mode=conversion_mode,
                    preserve_diagrams=preserve_diagrams,
                    fix_formatting=fix_formatting,
                    compact_layout=compact_layout,
                    ai_enhance=ai_enhance,
                    preserve_tables=preserve_tables,
                    preserve_images=preserve_images,
                    preserve_layout=preserve_layout,
                    auto_ocr=auto_ocr,
                    roundtrip_qa=roundtrip_qa,
                )
            ),
            None,
        )
    elif tool == "pdf-to-excel":
        operation, payload = (
            lambda _: _run_batch(
                lambda data: pdf_to_xlsx(
                    data,
                    page_ranges=ranges,
                    merge_sheets=merge_sheets,
                    use_ocr=use_ocr,
                    ai_enhance=ai_enhance,
                )
            ),
            None,
        )
    elif tool == "pdf-to-powerpoint":
        operation, payload = (
            lambda _: _run_batch(
                lambda data: pdf_to_pptx(
                    data,
                    mode=pptx_mode,
                    page_ranges=ranges,
                    use_ocr=use_ocr,
                    ai_enhance=ai_enhance,
                )
            ),
            None,
        )
    elif tool == "pdf-to-jpg":
        operation, payload = (
            lambda _: _run_batch(
                lambda data: pdf_to_jpg(data, dpi, image_format, image_quality, ranges, mode=jpg_mode)
            ),
            None,
        )
    elif tool == "images-to-pdf":
        parsed_img_rots = json.loads(rotations) if rotations else None
        operation, payload = (
            lambda _: images_to_pdf(
                [(file.filename or "image", data) for file, data in zip(files, contents)],
                page_size,
                orientation,
                margin,
                parsed_img_rots,
                separate_pdfs,
                ai_enhance=ai_enhance,
                ocr_searchable=ocr_searchable,
            ),
            None,
        )
    elif tool in {"word-to-pdf", "excel-to-pdf", "powerpoint-to-pdf"}:
        default_ext = {"word-to-pdf": ".docx", "excel-to-pdf": ".xlsx", "powerpoint-to-pdf": ".pptx"}[tool]
        sheets = [s.strip() for s in sheet_names.split(",") if s.strip()] or None
        if len(named_contents) == 1:
            ext = Path(named_contents[0][0]).suffix.lower() or default_ext
            operation, payload = (
                lambda data, ext=ext: office_to_pdf(
                    data,
                    ext,
                    page_size=page_size,
                    orientation=orientation,
                    margin=margin,
                    sheet_names=sheets,
                    fit_columns=fit_columns,
                    fit_page=fit_page,
                    slide_ranges=slide_ranges,
                    ai_enhance=ai_enhance,
                ),
                named_contents[0][1],
            )
        else:
            def _run_office_batch(_):
                from .pdf_ops import PdfResult

                out_list: list[PdfResult] = []
                for fname, data in named_contents:
                    ext = Path(fname).suffix.lower() or default_ext
                    res = office_to_pdf(
                        data,
                        ext,
                        page_size=page_size,
                        orientation=orientation,
                        margin=margin,
                        sheet_names=sheets,
                        fit_columns=fit_columns,
                        fit_page=fit_page,
                        slide_ranges=slide_ranges,
                        ai_enhance=ai_enhance,
                    )
                    stem = Path(fname).stem or "document"
                    out_list.append(PdfResult(res.content, f"{stem}.pdf", res.media_type, metadata=res.metadata))
                return out_list

            operation, payload = _run_office_batch, None
    elif tool == "html-to-pdf":
        if named_contents:
            operation, payload = (
                lambda _: _run_batch(
                    lambda data: html_to_pdf(
                        html_bytes=data,
                        page_size=page_size,
                        orientation=orientation,
                        margin=margin,
                        ai_enhance=ai_enhance,
                    )
                ),
                None,
            )
        else:
            operation, payload = (
                lambda _: html_to_pdf(
                    html_content=html_content,
                    html_url=html_url,
                    page_size=page_size,
                    orientation=orientation,
                    margin=margin,
                    ai_enhance=ai_enhance,
                ),
                None,
            )
    elif tool == "pdf-to-pdfa":
        operation, payload = (
            lambda _: _run_batch(
                lambda data: pdf_to_pdfa(data, level=pdfa_level, flatten_annotations=flatten_annotations)
            ),
            None,
        )
    elif tool in {"protect", "unlock"}:
        operation, payload = (lambda data: protect(data, password)) if tool == "protect" else (lambda data: unlock(data, password)), contents[0]
    elif tool == "watermark":
        operation, payload = (
            lambda data: watermark(
                data,
                watermark_text,
                opacity=watermark_opacity,
                color=watermark_color,
                rotation=watermark_rotation,
                position=watermark_position,
                page_ranges=ranges,
                font_size=watermark_font_size,
                image_base64=watermark_image,
            ),
            contents[0],
        )
    elif tool == "page-numbers":
        operation, payload = (
            lambda data: add_page_numbers(
                data,
                start=start_number,
                position=number_position,
                number_format=number_format,
                start_page=start_page,
                end_page=end_page,
                skip_first=skip_first,
                page_ranges=ranges,
                font_family=font_family,
                font_size=font_size,
                color=font_color,
                opacity=opacity,
                margin_x=margin_x,
                margin_y=margin_y,
            ),
            contents[0],
        )
    elif tool in {"edit", "sign"}:
        try:
            parsed_actions = json.loads(actions or "[]")
            parsed_order = [int(x.strip()) for x in page_order.split(",") if x.strip()] if page_order else None
            parsed_rots = json.loads(rotations) if rotations else None
        except (json.JSONDecodeError, ValueError) as exc:
            raise HTTPException(400, "Actions or page order must be valid") from exc
        operation, payload = lambda data: edit(data, parsed_actions, page_order=parsed_order, rotations=parsed_rots), contents[0]
    elif tool == "redact":
        try:
            rectangles = json.loads(redact_rectangles or "[]")
        except json.JSONDecodeError as exc:
            raise HTTPException(400, "Redaction rectangles must be valid JSON") from exc
        operation, payload = lambda data: redact(data, rectangles), contents[0]
    elif tool == "compare":
        operation, payload = lambda data: compare(data[0], data[1]), contents[:2]
    elif tool == "repair":
        operation, payload = repair, contents[0]
    elif tool == "ocr":
        operation, payload = lambda data: ocr_pdf(data, language=ocr_language, engine=ocr_engine), contents[0]
    elif tool == "extract-text":
        operation = lambda data: _text_result(data)
        payload = contents[0]
    elif tool == "metadata":
        operation = lambda data: _json_result(metadata(data))
        payload = contents[0]
    else:
        operation, payload = images_zip, contents[0]

    job_options = {"use_ocr": use_ocr, "ocr_searchable": ocr_searchable}
    if len(named_contents) == 1 and tool not in {"merge", "compare", "metadata"}:
        from .pdf_ops import PdfResult

        input_stem = _safe_stem(named_contents[0][0])
        base_op = operation

        def _preserve_filename_op(arg):
            res = base_op(arg)
            if isinstance(res, list):
                if len(res) == 1:
                    item = res[0]
                    ext = Path(item.filename).suffix
                    return [PdfResult(item.content, f"{input_stem}{ext}", item.media_type, metadata=item.metadata)]
                return [
                    PdfResult(
                        item.content,
                        f"{input_stem}-{item.filename}" if not item.filename.startswith(f"{input_stem}-") else item.filename,
                        item.media_type,
                        metadata=item.metadata,
                    )
                    for item in res
                ]
            ext = Path(res.filename).suffix
            return PdfResult(res.content, f"{input_stem}{ext}", res.media_type, metadata=res.metadata)

        operation = _preserve_filename_op

    background_tasks.add_task(jobs.run, job, operation, payload, job_options)
    return jobs.response(job)


def _build_single_file_operation(tool: str, filename: str, data: bytes, opts: dict[str, Any]):
    """Construct a per-file conversion callable shared between single jobs & stateless batch tasks."""
    if tool == "split":
        return lambda _: split(data, opts.get("ranges"), bool(opts.get("every_page")), bool(opts.get("merge_ranges")))
    if tool == "rotate":
        return lambda _: rotate(data, int(opts.get("degrees", 90)), opts.get("page_numbers"), opts.get("per_page_rotations"))
    if tool == "compress":
        tdpi = int(opts["target_dpi"]) if opts.get("target_dpi") not in (None, "") else None
        jq = int(opts["jpeg_quality"]) if opts.get("jpeg_quality") not in (None, "") else None
        strip = bool(opts.get("strip_streams", True))
        return lambda _: compress(
            data,
            str(opts.get("quality", "recommended")),
            target_dpi=tdpi,
            jpeg_quality=jq,
            strip_streams=strip,
        )
    if tool == "pdf-to-word":
        return lambda _: pdf_to_docx(
            data,
            use_ocr=bool(opts.get("use_ocr", False)),
            mode=str(opts.get("conversion_mode", "advanced")),
            preserve_diagrams=bool(opts.get("preserve_diagrams", True)),
            fix_formatting=bool(opts.get("fix_formatting", True)),
            compact_layout=bool(opts.get("compact_layout", True)),
            ai_enhance=bool(opts.get("ai_enhance", True)),
            preserve_tables=bool(opts.get("preserve_tables", True)),
            preserve_images=bool(opts.get("preserve_images", True)),
            preserve_layout=bool(opts.get("preserve_layout", True)),
            auto_ocr=bool(opts.get("auto_ocr", True)),
            roundtrip_qa=bool(opts.get("roundtrip_qa", True)),
        )
    if tool == "pdf-to-excel":
        return lambda _: pdf_to_xlsx(
            data,
            page_ranges=opts.get("ranges"),
            merge_sheets=bool(opts.get("merge_sheets", False)),
            use_ocr=bool(opts.get("use_ocr", False)),
            ai_enhance=bool(opts.get("ai_enhance", True)),
        )
    if tool == "pdf-to-powerpoint":
        return lambda _: pdf_to_pptx(
            data,
            mode=str(opts.get("pptx_mode", "hybrid")),
            page_ranges=opts.get("ranges"),
            use_ocr=bool(opts.get("use_ocr", False)),
            ai_enhance=bool(opts.get("ai_enhance", True)),
        )
    if tool == "pdf-to-jpg":
        return lambda _: pdf_to_jpg(
            data,
            int(opts.get("dpi", 150)),
            str(opts.get("image_format", "jpg")),
            int(opts.get("image_quality", 88)),
            opts.get("ranges"),
            mode=str(opts.get("jpg_mode", "pages")),
        )
    if tool == "images-to-pdf":
        return lambda _: images_to_pdf(
            [(filename, data)],
            str(opts.get("page_size", "a4")),
            str(opts.get("orientation", "portrait")),
            float(opts.get("margin", 24)),
            None,
            False,
            ai_enhance=bool(opts.get("ai_enhance", True)),
            ocr_searchable=bool(opts.get("ocr_searchable", False)),
        )
    if tool in {"word-to-pdf", "excel-to-pdf", "powerpoint-to-pdf"}:
        default_ext = {"word-to-pdf": ".docx", "excel-to-pdf": ".xlsx", "powerpoint-to-pdf": ".pptx"}[tool]
        ext = Path(filename).suffix.lower() or default_ext
        sheets_raw = str(opts.get("sheet_names", "") or "")
        sheets = [s.strip() for s in sheets_raw.split(",") if s.strip()] or None
        return lambda _: office_to_pdf(
            data,
            ext,
            page_size=str(opts.get("page_size", "a4")),
            orientation=str(opts.get("orientation", "portrait")),
            margin=float(opts.get("margin", 24)),
            sheet_names=sheets,
            fit_columns=bool(opts.get("fit_columns", False)),
            fit_page=bool(opts.get("fit_page", False)),
            slide_ranges=opts.get("slide_ranges"),
            ai_enhance=bool(opts.get("ai_enhance", True)),
        )
    if tool == "html-to-pdf":
        return lambda _: html_to_pdf(
            html_bytes=data if data else None,
            html_content=str(opts.get("html_content", "")),
            html_url=str(opts.get("html_url", "")),
            page_size=str(opts.get("page_size", "a4")),
            orientation=str(opts.get("orientation", "portrait")),
            margin=float(opts.get("margin", 36)),
            ai_enhance=bool(opts.get("ai_enhance", True)),
        )
    if tool == "pdf-to-pdfa":
        return lambda _: pdf_to_pdfa(
            data,
            level=str(opts.get("pdfa_level", "2b")),
            flatten_annotations=bool(opts.get("flatten_annotations", True)),
        )
    if tool == "protect":
        return lambda _: protect(data, str(opts.get("password", "")))
    if tool == "unlock":
        return lambda _: unlock(data, str(opts.get("password", "")))
    if tool == "watermark":
        return lambda _: watermark(
            data,
            str(opts.get("watermark_text", "")),
            opacity=float(opts.get("watermark_opacity", 0.22)),
            color=str(opts.get("watermark_color", "#3b4d6b")),
            rotation=int(opts.get("watermark_rotation", 45)),
            position=str(opts.get("watermark_position", "center")),
            page_ranges=opts.get("ranges"),
            font_size=int(opts.get("watermark_font_size", 44)),
            image_base64=str(opts.get("watermark_image", "")),
        )
    if tool == "page-numbers":
        return lambda _: add_page_numbers(
            data,
            start=int(opts.get("start_number", 1)),
            position=str(opts.get("number_position", "bottom-center")),
            number_format=str(opts.get("number_format", "1")),
            start_page=int(opts.get("start_page", 1)),
            end_page=opts.get("end_page"),
            skip_first=bool(opts.get("skip_first", False)),
            page_ranges=opts.get("ranges"),
            font_family=str(opts.get("font_family", "helv")),
            font_size=int(opts.get("font_size", 10)),
            color=str(opts.get("font_color", "#374151")),
            opacity=float(opts.get("opacity", 1.0)),
            margin_x=float(opts.get("margin_x", 36)),
            margin_y=float(opts.get("margin_y", 24)),
        )
    if tool == "ocr":
        return lambda _: ocr_pdf(
            data,
            language=str(opts.get("ocr_language", "eng")),
            engine=str(opts.get("ocr_engine", "auto")),
        )
    if tool == "repair":
        return lambda _: repair(data)
    if tool == "extract-text":
        return lambda _: _text_result(data)
    if tool == "metadata":
        return lambda _: _json_result(metadata(data))
    if tool == "extract-images":
        return lambda _: images_zip(data)
    raise ValueError(f"Tool '{tool}' does not support per-file batch execution")


# --- Chunked Upload Endpoints ---

@app.post("/api/v1/uploads/chunks/init")
async def init_chunk_upload(request: Request, payload: dict = Body(...)):
    tenant_id = _resolve_tenant_id(request)
    try:
        session = batch_manager.init_chunk_upload(
            tenant_id=tenant_id,
            tool=str(payload.get("tool") or ""),
            filename=str(payload.get("filename") or "upload.bin"),
            total_size=int(payload.get("total_size") or 0),
            total_chunks=int(payload.get("total_chunks") or 1),
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {
        "upload_id": session.upload_id,
        "chunk_size_bytes": settings.chunk_size_bytes,
        "total_chunks": session.total_chunks,
    }


@app.put("/api/v1/uploads/chunks/{upload_id}/{chunk_index}")
async def upload_chunk(
    upload_id: str,
    chunk_index: int,
    request: Request,
    chunk: UploadFile = File(...),
):
    tenant_id = _resolve_tenant_id(request)
    data = await chunk.read(settings.chunk_size_bytes * 2 + 1)
    try:
        session = batch_manager.save_chunk(upload_id, chunk_index, data, tenant_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"upload_id": upload_id, "received_chunks": session.received_chunks}


@app.post("/api/v1/uploads/chunks/{upload_id}/complete")
async def complete_chunk_upload(upload_id: str, request: Request):
    tenant_id = _resolve_tenant_id(request)
    try:
        staged_key, filename, raw = batch_manager.finalize_chunk_upload(upload_id, tenant_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"staged_key": staged_key, "filename": filename, "size_bytes": len(raw)}


# --- Stateless Batch Endpoints ---

@app.post("/api/v1/batches", status_code=202)
async def create_batch(
    request: Request,
    tool: str = Form(...),
    files: list[UploadFile] = File(default=[]),
    staged_items: str = Form("[]"),
    ranges: str | None = Form(None),
    every_page: bool = Form(False),
    merge_ranges: bool = Form(False),
    degrees: int = Form(90),
    quality: str = Form("recommended"),
    target_dpi: int | None = Form(None),
    jpeg_quality: int | None = Form(None),
    strip_streams: bool = Form(True),
    password: str = Form(""),
    dpi: int = Form(150),
    image_format: str = Form("jpg"),
    image_quality: int = Form(88),
    jpg_mode: str = Form("pages"),
    page_size: str = Form("a4"),
    orientation: str = Form("portrait"),
    margin: float = Form(24),
    ocr_searchable: bool = Form(False),
    use_ocr: bool = Form(False),
    conversion_mode: str = Form("advanced"),
    preserve_diagrams: bool = Form(True),
    preserve_tables: bool = Form(True),
    preserve_images: bool = Form(True),
    preserve_layout: bool = Form(True),
    auto_ocr: bool = Form(True),
    roundtrip_qa: bool = Form(True),
    fix_formatting: bool = Form(True),
    compact_layout: bool = Form(True),
    ai_enhance: bool = Form(True),
    merge_sheets: bool = Form(False),
    pptx_mode: str = Form("hybrid"),
    html_content: str = Form(""),
    html_url: str = Form(""),
    pdfa_level: str = Form("2b"),
    flatten_annotations: bool = Form(True),
    sheet_names: str = Form(""),
    fit_columns: bool = Form(False),
    fit_page: bool = Form(False),
    slide_ranges: str | None = Form(None),
    ocr_language: str = Form("eng"),
    ocr_engine: str = Form("auto"),
):
    if tool not in {entry["id"] for entry in TOOLS}:
        raise HTTPException(404, "Unknown tool")
    tenant_id = _resolve_tenant_id(request)

    named_files: list[tuple[str, bytes]] = []
    for idx, f in enumerate(files, 1):
        data = await read_file(f)
        named_files.append((f.filename or f"file-{idx}", data))

    try:
        staged_list = json.loads(staged_items or "[]")
    except json.JSONDecodeError as exc:
        raise HTTPException(400, "Invalid staged_items JSON") from exc

    for entry in staged_list:
        skey = str(entry.get("staged_key") or "")
        fname = str(entry.get("filename") or "staged.bin")
        if not skey or not skey.startswith(f"staged/{batch_manager._safe_id(tenant_id)}/") or not storage.exists(skey):
            raise HTTPException(404, f"Staged upload not found: {fname}")
        with storage.open(skey) as stream:
            named_files.append((fname, stream.read()))
        storage.delete(skey)

    if tool == "html-to-pdf" and not named_files and (html_content.strip() or html_url.strip()):
        named_files.append(("webpage.html", b""))

    if not named_files:
        raise HTTPException(400, "Upload at least one file to start a batch")

    options = {
        "ranges": ranges,
        "every_page": every_page,
        "merge_ranges": merge_ranges,
        "degrees": degrees,
        "quality": quality,
        "target_dpi": target_dpi,
        "jpeg_quality": jpeg_quality,
        "strip_streams": strip_streams,
        "password": password,
        "dpi": dpi,
        "image_format": image_format,
        "image_quality": image_quality,
        "jpg_mode": jpg_mode,
        "page_size": page_size,
        "orientation": orientation,
        "margin": margin,
        "ocr_searchable": ocr_searchable,
        "use_ocr": use_ocr,
        "conversion_mode": conversion_mode,
        "preserve_diagrams": preserve_diagrams,
        "preserve_tables": preserve_tables,
        "preserve_images": preserve_images,
        "preserve_layout": preserve_layout,
        "auto_ocr": auto_ocr,
        "roundtrip_qa": roundtrip_qa,
        "fix_formatting": fix_formatting,
        "compact_layout": compact_layout,
        "ai_enhance": ai_enhance,
        "merge_sheets": merge_sheets,
        "pptx_mode": pptx_mode,
        "html_content": html_content,
        "html_url": html_url,
        "pdfa_level": pdfa_level,
        "flatten_annotations": flatten_annotations,
        "sheet_names": sheet_names,
        "fit_columns": fit_columns,
        "fit_page": fit_page,
        "slide_ranges": slide_ranges,
        "ocr_language": ocr_language,
        "ocr_engine": ocr_engine,
    }
    try:
        batch = await batch_manager.create_and_start_batch(
            tool=tool,
            tenant_id=tenant_id,
            files=named_files,
            options=options,
            operation_factory=lambda fname, raw, opt: _build_single_file_operation(tool, fname, raw, opt),
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return batch_manager.serialize_batch(batch)


@app.get("/api/v1/batches/{batch_id}")
async def get_batch_status(batch_id: str, request: Request):
    batch = await batch_manager.get_batch(batch_id, _resolve_tenant_id(request))
    if not batch:
        raise HTTPException(404, "Batch not found or expired")
    return batch_manager.serialize_batch(batch)


@app.post("/api/v1/batches/{batch_id}/retry")
async def retry_batch_items(batch_id: str, request: Request, task_id: str | None = None):
    tenant_id = _resolve_tenant_id(request)
    existing = await batch_manager.get_batch(batch_id, tenant_id)
    if not existing:
        raise HTTPException(404, "Batch not found or expired")
    tool_name = existing.tool
    batch = await batch_manager.retry_failed(
        batch_id,
        tenant_id,
        lambda fname, raw, opt: _build_single_file_operation(tool_name, fname, raw, opt),
        task_id=task_id,
    )
    if not batch:
        raise HTTPException(404, "Batch not found or expired")
    return batch_manager.serialize_batch(batch)


@app.post("/api/v1/batches/{batch_id}/cancel")
async def cancel_batch_items(batch_id: str, request: Request, task_id: str | None = None):
    batch = await batch_manager.cancel_batch(batch_id, _resolve_tenant_id(request), task_id=task_id)
    if not batch:
        raise HTTPException(404, "Batch not found or expired")
    return batch_manager.serialize_batch(batch)


@app.get("/api/v1/batches/{batch_id}/zip")
async def download_batch_zip(batch_id: str, request: Request, dt: str | None = None):
    tenant_id = _resolve_tenant_id(request)
    batch = await batch_manager.get_batch(batch_id, tenant_id)
    if not batch:
        raise HTTPException(404, "Batch not found or expired")
    if dt is not None and not batch_manager.verify_download_token(batch_id, "__zip__", batch.tenant_id, dt):
        raise HTTPException(403, "Invalid or expired download link")
    archive = await asyncio.to_thread(batch_manager.build_success_zip, batch)
    if not archive:
        raise HTTPException(404, "No completed outputs available yet")
    return StreamingResponse(
        io.BytesIO(archive),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="fms-batch-{batch_id[:8]}.zip"'},
    )


@app.get("/api/v1/batches/{batch_id}/report")
async def download_batch_report(batch_id: str, request: Request, format: str = "csv", dt: str | None = None):
    batch = await batch_manager.get_batch(batch_id, _resolve_tenant_id(request))
    if not batch:
        raise HTTPException(404, "Batch not found or expired")
    if dt is not None and not batch_manager.verify_download_token(batch_id, "__zip__", batch.tenant_id, dt):
        raise HTTPException(403, "Invalid or expired download link")
    content, fname, ctype = batch_manager.build_report(batch, fmt=format)
    return StreamingResponse(
        io.BytesIO(content),
        media_type=ctype,
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.get("/api/v1/batches/{batch_id}/items/{task_id}/result")
async def download_batch_item_result(
    batch_id: str,
    task_id: str,
    request: Request,
    index: int = 0,
    inline: bool = False,
    dt: str | None = None,
):
    batch = await batch_manager.get_batch(batch_id, _resolve_tenant_id(request))
    if not batch:
        raise HTTPException(404, "Batch not found or expired")
    if dt is not None and not batch_manager.verify_download_token(batch_id, task_id, batch.tenant_id, dt):
        raise HTTPException(403, "Invalid or expired download link")
    item = next((it for it in batch.items if it.task_id == task_id), None)
    if not item or item.status != "completed" or index < 0 or index >= len(item.result_keys):
        raise HTTPException(404, "Batch item output not found")
    stream = storage.open(item.result_keys[index])
    return StreamingResponse(
        stream,
        media_type=item.result_types[index],
        headers={"Content-Disposition": _content_disposition(item.result_names[index], inline=inline)},
    )


async def _build_result_preview(
    raw: bytes,
    filename: str,
    media_type: str = "",
    *,
    page: int = 1,
    dpi: int = 150,
    password: str | None = None,
) -> dict:
    """Build a structured preview payload for any PDF tool output format."""
    name = (filename or "").lower()
    mime = (media_type or "").lower()
    if name.endswith(".docx") or "wordprocessingml" in mime:
        res = await asyncio.to_thread(render_docx_preview, raw)
        return {"type": "docx", **res}
    if name.endswith(".xlsx") or "spreadsheetml" in mime:
        res = await asyncio.to_thread(render_xlsx_preview, raw)
        return {"type": "xlsx", **res}
    if name.endswith(".pptx") or "presentationml" in mime:
        res = await asyncio.to_thread(render_pptx_preview, raw)
        return {"type": "pptx", **res}
    if name.endswith(".pdf") or mime == "application/pdf":
        return await asyncio.to_thread(render_pdf_page, raw, page, dpi, password)
    if (
        mime.startswith("image/")
        or name.endswith((".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"))
    ):
        return await asyncio.to_thread(render_image_preview, raw, filename, media_type)
    if name.endswith(".zip") or mime == "application/zip":
        return await asyncio.to_thread(render_zip_preview, raw)
    if name.endswith(".json") or mime == "application/json":
        return await asyncio.to_thread(render_text_preview, raw, is_json=True)
    if name.endswith((".txt", ".csv", ".md", ".log")) or mime.startswith("text/"):
        return await asyncio.to_thread(render_text_preview, raw, is_json=False)
    raise HTTPException(400, f"Preview is not supported for '{filename or media_type}'")


@app.get("/api/v1/batches/{batch_id}/items/{task_id}/preview")
async def preview_batch_item_result(
    batch_id: str,
    task_id: str,
    request: Request,
    page: int = 1,
    dpi: int = 150,
    index: int = 0,
    password: str | None = None,
    dt: str | None = None,
):
    batch = await batch_manager.get_batch(batch_id, _resolve_tenant_id(request))
    if not batch:
        raise HTTPException(404, "Batch not found or expired")
    if dt is not None and not batch_manager.verify_download_token(batch_id, task_id, batch.tenant_id, dt):
        raise HTTPException(403, "Invalid or expired download link")
    item = next((it for it in batch.items if it.task_id == task_id), None)
    if not item or item.status != "completed" or not item.result_keys:
        raise HTTPException(404, "Completed batch item output not found")
    idx = max(0, min(index, len(item.result_keys) - 1))
    with storage.open(item.result_keys[idx]) as stream:
        raw = stream.read()
    name = item.result_names[idx] if idx < len(item.result_names) else ""
    mtype = item.result_types[idx] if idx < len(item.result_types) else ""
    return await _build_result_preview(raw, name, mtype, page=page, dpi=dpi, password=password)


@app.delete("/api/v1/batches/{batch_id}", status_code=204)
async def delete_batch_endpoint(batch_id: str, request: Request):
    batch = await batch_manager.get_batch(batch_id, _resolve_tenant_id(request))
    if not batch:
        raise HTTPException(404, "Batch not found")
    batch_manager._delete_batch_files(batch)
    return Response(status_code=204)


def _text_result(data: bytes):
    text, pages = extract_text(data)
    from .pdf_ops import PdfResult

    return PdfResult(text.encode("utf-8"), f"extracted-text-{pages}-pages.txt", "text/plain; charset=utf-8")


def _json_result(data: dict):
    from .pdf_ops import PdfResult

    return PdfResult(json.dumps(data, indent=2).encode("utf-8"), "metadata.json", "application/json")


@app.get("/api/v1/jobs/{job_id}")
async def get_job(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    return jobs.response(job)


@app.get("/api/v1/jobs/{job_id}/result")
async def get_result(job_id: str, inline: bool = False):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    if job.status != "completed":
        raise HTTPException(409, "Job is not complete")
    if len(job.result_keys) == 1:
        stream = storage.open(job.result_keys[0])
        return StreamingResponse(
            stream,
            media_type=job.result_types[0],
            headers={"Content-Disposition": _content_disposition(job.result_names[0], inline=inline)},
        )
    # Multiple split results are returned as a ZIP without persisting another copy.
    archive = io.BytesIO()
    import zipfile

    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zipped:
        for key, name in zip(job.result_keys, job.result_names):
            with storage.open(key) as stream:
                zipped.writestr(name, stream.read())
    archive.seek(0)
    return StreamingResponse(archive, media_type="application/zip", headers={"Content-Disposition": _content_disposition("results.zip", inline=False)})


@app.get("/api/v1/jobs/{job_id}/result/{index}")
async def get_result_item(job_id: str, index: int):
    job = jobs.get(job_id)
    if not job or job.status != "completed" or index < 0 or index >= len(job.result_keys):
        raise HTTPException(404, "Result not found")
    stream = storage.open(job.result_keys[index])
    return StreamingResponse(
        stream,
        media_type=job.result_types[index],
        headers={"Content-Disposition": _content_disposition(job.result_names[index], inline=True)},
    )


@app.get("/api/v1/jobs/{job_id}/preview")
async def preview_job_result(
    job_id: str,
    page: int = 1,
    dpi: int = 150,
    index: int = 0,
    password: str | None = None,
):
    job = jobs.get(job_id)
    if not job or job.status != "completed" or not job.result_keys:
        raise HTTPException(404, "Completed job result not found")
    idx = max(0, min(index, len(job.result_keys) - 1))
    with storage.open(job.result_keys[idx]) as stream:
        raw = stream.read()
    name = job.result_names[idx] if idx < len(job.result_names) else ""
    mtype = job.result_types[idx] if idx < len(job.result_types) else ""
    return await _build_result_preview(raw, name, mtype, page=page, dpi=dpi, password=password)


def _require_monitor_auth(
    x_monitor_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
) -> None:
    token = x_monitor_token
    if not token and authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
    if not monitor.verify_token(token):
        raise HTTPException(401, "Monitor authentication required")


@app.post("/api/v1/monitor/unlock")
async def unlock_monitor(request: Request, payload: dict = Body(...)):
    pwd = str(payload.get("password") or "")
    ip = request.client.host if request.client else "local"
    ok, msg = monitor.verify_password(pwd, client_ip=ip)
    if not ok:
        raise HTTPException(403 if "wait" in msg.lower() else 401, msg)
    token, expires_at = monitor.issue_token()
    return {"token": token, "expires_at": expires_at}


@app.get("/api/v1/monitor/summary")
async def monitor_summary(
    x_monitor_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
):
    _require_monitor_auth(x_monitor_token, authorization)
    return monitor.summary()


@app.get("/api/v1/monitor/logs")
async def monitor_logs(
    category: str | None = None,
    status: str | None = None,
    search: str | None = None,
    limit: int = 200,
    x_monitor_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
):
    _require_monitor_auth(x_monitor_token, authorization)
    return {"events": monitor.read_events(category=category, status=status, search=search, limit=limit)}


@app.get("/api/v1/monitor/export")
async def monitor_export(
    vault_only: bool = False,
    x_monitor_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
):
    _require_monitor_auth(x_monitor_token, authorization)
    data = monitor.export_bundle(password_protected_only=vault_only)
    monitor.record("security", "monitor_export", "completed", output_bytes=len(data), detail=f"vault_only={vault_only}")
    return StreamingResponse(
        io.BytesIO(data),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="paperforge-logs-vault.zip"'},
    )


@app.delete("/api/v1/jobs/{job_id}", status_code=204)
async def delete_job(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    for key in job.result_keys:
        storage.delete(key)
    jobs.delete(job_id)
    return Response(status_code=204)


STATIC_DIR = Path(__file__).parent / "static"
AI_STATIC_DIR = STATIC_DIR / "ai"

app.include_router(ai_router)


@app.middleware("http")
async def add_iframe_csp_and_monitor(request: Request, call_next):
    import time

    started = time.perf_counter()
    path = request.url.path
    # Skip noisy static asset & monitor polling entries
    skip_log = path.startswith("/ai-assets/") or path.startswith("/api/v1/monitor/") or path == "/api/v1/health"
    try:
        response = await call_next(request)
    except Exception as exc:
        if not skip_log:
            monitor.record(
                "http",
                f"{request.method} {path}",
                "error",
                duration_ms=(time.perf_counter() - started) * 1000.0,
                http_status=500,
                client_ip=request.client.host if request.client else None,
                detail=str(exc),
            )
        raise
    if path.startswith("/ai"):
        response.headers["Content-Security-Policy"] = get_ai_settings().iframe_ancestors_header
        response.headers["X-Content-Type-Options"] = "nosniff"
    if not skip_log and path.startswith("/api/"):
        category = "ai_feature" if path.startswith("/api/v1/ai/") else "http"
        status_lbl = "completed" if response.status_code < 400 else ("denied" if response.status_code in (401, 403) else "failed")
        cl_hdr = response.headers.get("content-length")
        out_b = int(cl_hdr) if (cl_hdr and cl_hdr.isdigit()) else None
        in_hdr = request.headers.get("content-length")
        in_b = int(in_hdr) if (in_hdr and in_hdr.isdigit()) else None
        monitor.record(
            category,
            f"{request.method} {path}",
            status_lbl,
            duration_ms=(time.perf_counter() - started) * 1000.0,
            http_status=response.status_code,
            input_bytes=in_b,
            output_bytes=out_b,
            client_ip=request.client.host if request.client else None,
        )
    return response


if (AI_STATIC_DIR / "assets").exists():
    app.mount("/ai-assets/assets", StaticFiles(directory=AI_STATIC_DIR / "assets"), name="ai-assets")


@app.get("/")
async def home():
    unified_index = AI_STATIC_DIR / "index.html"
    if not unified_index.exists():
        raise HTTPException(503, "Frontend is not built yet. Run `npm run build` in frontend/.")
    return FileResponse(unified_index)


@app.get("/ai")
@app.get("/ai/{full_path:path}")
async def ai_workspace(full_path: str = ""):
    index_file = AI_STATIC_DIR / "index.html"
    if not index_file.exists():
        raise HTTPException(503, "AI Document Intelligence frontend is not built yet. Run `npm run build` in frontend/.")
    return FileResponse(index_file)


@app.get("/monitor")
@app.get("/monitor/{full_path:path}")
async def monitor_workspace(full_path: str = ""):
    index_file = AI_STATIC_DIR / "index.html"
    if not index_file.exists():
        raise HTTPException(503, "Frontend is not built yet. Run `npm run build` in frontend/.")
    return FileResponse(index_file)
