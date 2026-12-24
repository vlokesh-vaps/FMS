from __future__ import annotations

import asyncio
import io
import json
from contextlib import asynccontextmanager
from pathlib import Path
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
from .config import get_settings
from .conversions_advanced import render_pptx_preview, render_xlsx_preview
from .jobs import JobStore
from .monitoring import get_monitor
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
monitor = get_monitor(settings)


@asynccontextmanager
async def lifespan(_: FastAPI):
    ai_cfg = get_ai_settings()

    async def _periodic_temp_sweeper():
        while True:
            await asyncio.sleep(ai_cfg.temp_sweep_interval_seconds)
            cleanup_expired_temp_dirs(ai_cfg)

    sweeper_task = asyncio.create_task(_periodic_temp_sweeper())
    try:
        yield
    finally:
        sweeper_task.cancel()
        jobs.cleanup_expired()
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
    orig_size = sum(len(c) for c in contents) or len(html_content.encode("utf-8"))
    job = await jobs.create(tool, original_bytes=orig_size)

    def _run_batch(fn):
        from .pdf_ops import PdfResult

        if len(named_contents) == 1:
            return fn(named_contents[0][1])
        results: list[PdfResult] = []
        for fname, data in named_contents:
            stem = Path(fname).stem or "document"
            out = fn(data)
            items = out if isinstance(out, list) else [out]
            for item in items:
                ext = Path(item.filename).suffix
                out_name = f"{stem}-{item.filename}" if len(items) > 1 else f"{stem}{ext}"
                results.append(PdfResult(item.content, out_name, item.media_type, metadata=item.metadata))
        return results

    if tool == "merge":
        operation, payload = merge, contents
    elif tool == "split":
        operation, payload = lambda data: split(data, ranges, every_page, merge_ranges), contents[0]
    elif tool == "rotate":
        parsed_per_page = json.loads(per_page_rotations) if per_page_rotations else None
        operation, payload = lambda data: rotate(data, degrees, page_numbers, parsed_per_page), contents[0]
    elif tool == "compress":
        operation, payload = lambda data: compress(data, quality), contents[0]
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

    background_tasks.add_task(jobs.run, job, operation, payload)
    return jobs.response(job)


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
async def get_result(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    if job.status != "completed":
        raise HTTPException(409, "Job is not complete")
    if len(job.result_keys) == 1:
        stream = storage.open(job.result_keys[0])
        return StreamingResponse(stream, media_type=job.result_types[0], headers={"Content-Disposition": f'attachment; filename="{job.result_names[0]}"'})
    # Multiple split results are returned as a ZIP without persisting another copy.
    archive = io.BytesIO()
    import zipfile

    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zipped:
        for key, name in zip(job.result_keys, job.result_names):
            with storage.open(key) as stream:
                zipped.writestr(name, stream.read())
    archive.seek(0)
    return StreamingResponse(archive, media_type="application/zip", headers={"Content-Disposition": 'attachment; filename="results.zip"'})


@app.get("/api/v1/jobs/{job_id}/result/{index}")
async def get_result_item(job_id: str, index: int):
    job = jobs.get(job_id)
    if not job or job.status != "completed" or index < 0 or index >= len(job.result_keys):
        raise HTTPException(404, "Result not found")
    stream = storage.open(job.result_keys[index])
    return StreamingResponse(stream, media_type=job.result_types[index], headers={"Content-Disposition": f'inline; filename="{job.result_names[index]}"'})


@app.get("/api/v1/jobs/{job_id}/preview")
async def preview_job_result(job_id: str, page: int = 1, dpi: int = 150):
    job = jobs.get(job_id)
    if not job or job.status != "completed" or not job.result_keys:
        raise HTTPException(404, "Completed job result not found")
    with storage.open(job.result_keys[0]) as stream:
        raw = stream.read()
    name = (job.result_names[0] if job.result_names else "").lower()
    if name.endswith(".docx"):
        return await asyncio.to_thread(render_docx_preview, raw)
    if name.endswith(".xlsx"):
        return await asyncio.to_thread(render_xlsx_preview, raw)
    if name.endswith(".pptx"):
        return await asyncio.to_thread(render_pptx_preview, raw)
    if name.endswith(".pdf"):
        return await asyncio.to_thread(render_pdf_page, raw, page, dpi)
    raise HTTPException(400, "Preview is only supported for PDF, DOCX, XLSX, and PPTX results")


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
        monitor.record(
            category,
            f"{request.method} {path}",
            status_lbl,
            duration_ms=(time.perf_counter() - started) * 1000.0,
            http_status=response.status_code,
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
