"""Conversion and advanced editing adapters used by the Phase 2-4 API."""

from __future__ import annotations

import base64
import difflib
import io
import json
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import pymupdf as fitz

from .pdf_ops import PdfOperationError, PdfResult, _open, parse_page_ranges


def _color(value: str | None, default: tuple[float, float, float] = (0.15, 0.2, 0.3)):
    if not value:
        return default
    value = value.lstrip("#")
    if len(value) != 6:
        return default
    try:
        return tuple(int(value[i : i + 2], 16) / 255 for i in (0, 2, 4))
    except ValueError:
        return default


def inspect_pdf(data: bytes, dpi: int = 96, max_pages: int = 40) -> dict[str, Any]:
    """Inspect PDF page count, encryption status, dimensions, scan detection, and render thumbnails."""
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise PdfOperationError("The uploaded file is not a readable PDF") from exc
    try:
        encrypted = bool(doc.needs_pass)
        if encrypted:
            return {"page_count": len(doc), "encrypted": True, "page_sizes": [], "thumbnails": []}
        scale = max(0.25, min(dpi / 72.0, 2.5))
        mat = fitz.Matrix(scale, scale)
        page_sizes: list[dict[str, float]] = []
        thumbnails: list[str] = []
        total_chars = 0
        has_images = False
        for idx, page in enumerate(doc):
            page_sizes.append({"width": round(page.rect.width, 2), "height": round(page.rect.height, 2)})
            if idx < 5:
                total_chars += len(page.get_text("text").strip())
                if page.get_images(full=True):
                    has_images = True
            if idx < max_pages:
                pix = page.get_pixmap(matrix=mat, alpha=False)
                b64 = base64.b64encode(pix.tobytes("png")).decode("ascii")
                thumbnails.append(f"data:image/png;base64,{b64}")
        checked_pages = max(1, min(len(doc), 5))
        is_scanned_likely = has_images and (total_chars / checked_pages) < 25
        return {
            "page_count": len(doc),
            "encrypted": False,
            "is_scanned_likely": is_scanned_likely,
            "selectable_chars": total_chars,
            "page_sizes": page_sizes,
            "thumbnails": thumbnails,
        }
    finally:
        doc.close()


def render_pdf_page(
    data: bytes,
    page_number: int = 1,
    dpi: int = 150,
    password: str | None = None,
) -> dict[str, Any]:
    """Render a single PDF page at crisp resolution for the PDF Editor / Sign / Result preview."""
    doc = _open(data)
    try:
        if doc.needs_pass:
            if not password:
                return {
                    "type": "pdf_encrypted",
                    "encrypted": True,
                    "needs_password": True,
                    "wrong_password": False,
                    "message": "This PDF is password-protected. Enter the password to preview it.",
                }
            if not doc.authenticate(password):
                return {
                    "type": "pdf_encrypted",
                    "encrypted": True,
                    "needs_password": True,
                    "wrong_password": True,
                    "message": "Incorrect password. Please try again to preview this PDF.",
                }
        idx = max(0, min(page_number - 1, len(doc) - 1))
        page = doc[idx]
        scale = max(0.5, min(dpi / 72.0, 3.0))
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
        b64 = base64.b64encode(pix.tobytes("png")).decode("ascii")
        return {
            "type": "pdf",
            "page": idx + 1,
            "page_count": len(doc),
            "width": round(page.rect.width, 2),
            "height": round(page.rect.height, 2),
            "image": f"data:image/png;base64,{b64}",
        }
    finally:
        doc.close()


def pdf_to_jpg(
    data: bytes,
    dpi: int = 150,
    image_format: str = "jpg",
    image_quality: int = 88,
    page_ranges: str | None = None,
    mode: str = "pages",
) -> list[PdfResult]:
    document = _open(data)
    try:
        fmt = "png" if image_format.lower() == "png" else "jpg"
        media = "image/png" if fmt == "png" else "image/jpeg"
        pages = list(range(len(document))) if not page_ranges else parse_page_ranges(page_ranges, len(document))
        q = max(20, min(image_quality, 100))

        if mode == "extract":
            from PIL import Image

            seen_xrefs: set[int] = set()
            extracted: list[PdfResult] = []
            for idx in pages:
                for img_info in document[idx].get_images(full=True):
                    xref = img_info[0]
                    if xref in seen_xrefs:
                        continue
                    seen_xrefs.add(xref)
                    try:
                        raw_dict = document.extract_image(xref)
                        img_bytes = raw_dict.get("image")
                        if not img_bytes:
                            continue
                        buf = io.BytesIO()
                        with Image.open(io.BytesIO(img_bytes)) as im:
                            if fmt == "png":
                                im.save(buf, format="PNG")
                            else:
                                im.convert("RGB").save(buf, format="JPEG", quality=q)
                        extracted.append(
                            PdfResult(
                                buf.getvalue(),
                                f"page-{idx + 1}-image-{len(extracted) + 1}.{fmt}",
                                media,
                            )
                        )
                    except Exception:
                        continue
            if not extracted:
                raise PdfOperationError("No embedded images were found in the selected pages")
            return extracted

        scale = max(1, min(dpi, 300)) / 72
        matrix = fitz.Matrix(scale, scale)
        results = []
        for idx in pages:
            page = document[idx]
            image = page.get_pixmap(matrix=matrix, alpha=False)
            raw = image.tobytes("png") if fmt == "png" else image.tobytes("jpg", jpg_quality=q)
            results.append(PdfResult(raw, f"page-{idx + 1}.{fmt}", media))
        return results
    finally:
        document.close()


def images_to_pdf(
    files: list[tuple[str, bytes]],
    page_size: str = "a4",
    orientation: str = "portrait",
    margin: float = 24,
    rotations: list[int] | None = None,
    separate_pdfs: bool = False,
    ai_enhance: bool = True,
    ocr_searchable: bool = False,
) -> list[PdfResult] | PdfResult:
    sizes = {"a4": (595, 842), "letter": (612, 792), "original": None}

    def _add_image_to_doc(doc: fitz.Document, name: str, data: bytes, rot: int, stats: dict[str, Any]) -> None:
        try:
            from PIL import Image

            pil_img = Image.open(io.BytesIO(data))
            if rot % 360 != 0:
                pil_img = pil_img.rotate(-(rot % 360), expand=True)
            buf = io.BytesIO()
            pil_img.convert("RGB").save(buf, format="PNG")
            img_bytes = buf.getvalue()
            if ai_enhance:
                from .ai_conversion_enhancer import preprocess_image_for_ocr

                img_bytes, skew = preprocess_image_for_ocr(img_bytes)
                if abs(skew) >= 0.4:
                    stats["deskewed_images"] += 1
            image = fitz.Pixmap(img_bytes)
        except Exception as exc:
            raise PdfOperationError(f"{name} is not a supported image") from exc
        width, height = image.width, image.height
        if page_size == "original":
            page_width, page_height = width, height
        else:
            page_width, page_height = sizes.get(page_size, sizes["a4"])
        if orientation == "landscape" and page_height > page_width:
            page_width, page_height = page_height, page_width
        page = doc.new_page(width=page_width, height=page_height)
        m = max(0.0, min(float(margin), min(page_width, page_height) / 3))
        box = fitz.Rect(m, m, page_width - m, page_height - m)
        scale = min(box.width / width, box.height / height)
        dw, dh = width * scale, height * scale
        x0 = (page_width - dw) / 2
        y0 = (page_height - dh) / 2
        drawn = fitz.Rect(x0, y0, x0 + dw, y0 + dh)
        page.insert_image(drawn, pixmap=image)

        if ocr_searchable:
            from .ai.services.ocr_service import extract_text_with_ocr

            ocr_txt, _ = extract_text_with_ocr(img_bytes)
            if ocr_txt.strip():
                # Embed invisible searchable OCR text layer (render_mode=3)
                page.insert_textbox(drawn, ocr_txt.strip(), fontsize=10, render_mode=3)
                stats["searchable_pages"] += 1

    rots = rotations or [0] * len(files)
    if not separate_pdfs and not ai_enhance and not ocr_searchable and page_size == "original" and float(margin) == 0 and all((r % 360) == 0 for r in rots):
        try:
            import img2pdf

            raw_pdf = img2pdf.convert([d for _, d in files])
            return PdfResult(raw_pdf, "images.pdf", metadata={"engine": "img2pdf", "pages": len(files)})
        except Exception:
            pass

    if separate_pdfs:
        results: list[PdfResult] = []
        for idx, ((name, data), rot) in enumerate(zip(files, rots), 1):
            doc = fitz.open()
            stats = {"ai_enhanced": ai_enhance, "deskewed_images": 0, "searchable_pages": 0}
            try:
                _add_image_to_doc(doc, name, data, rot, stats)
                stem = Path(name).stem or f"image-{idx}"
                results.append(PdfResult(doc.tobytes(garbage=4, deflate=True), f"{stem}.pdf", metadata=stats))
            finally:
                doc.close()
        return results

    output = fitz.open()
    stats = {"ai_enhanced": ai_enhance, "deskewed_images": 0, "searchable_pages": 0, "pages": len(files)}
    try:
        for idx, (name, data) in enumerate(files):
            rot = rots[idx] if idx < len(rots) else 0
            _add_image_to_doc(output, name, data, rot, stats)
        return PdfResult(output.tobytes(garbage=4, deflate=True), "images.pdf", metadata=stats)
    finally:
        output.close()


def pdf_to_docx(
    data: bytes,
    use_ocr: bool = False,
    mode: str = "advanced",
    preserve_diagrams: bool = True,
    fix_formatting: bool = True,
    compact_layout: bool = True,
    ai_enhance: bool = True,
    preserve_tables: bool = True,
    preserve_images: bool = True,
    preserve_layout: bool = True,
    auto_ocr: bool = True,
    roundtrip_qa: bool = True,
) -> PdfResult:
    from .pdf_to_docx_advanced import convert_pdf_to_docx_advanced

    result, stats = convert_pdf_to_docx_advanced(
        data,
        mode=mode,
        use_ocr=use_ocr,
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
    return PdfResult(
        result.content,
        result.filename,
        result.media_type,
        metadata=stats.to_dict(),
    )


def pdf_to_xlsx(
    data: bytes,
    page_ranges: str | None = None,
    merge_sheets: bool = False,
    use_ocr: bool = False,
    ai_enhance: bool = True,
) -> PdfResult:
    from .conversions_advanced import pdf_to_xlsx_advanced

    return pdf_to_xlsx_advanced(
        data,
        page_ranges=page_ranges,
        merge_sheets=merge_sheets,
        use_ocr=use_ocr,
        ai_enhance=ai_enhance,
    )


def pdf_to_pptx(
    data: bytes,
    mode: str = "hybrid",
    page_ranges: str | None = None,
    use_ocr: bool = False,
    ai_enhance: bool = True,
) -> PdfResult:
    from .conversions_advanced import pdf_to_pptx_advanced

    return pdf_to_pptx_advanced(
        data,
        mode=mode,
        page_ranges=page_ranges,
        use_ocr=use_ocr,
        ai_enhance=ai_enhance,
    )


def html_to_pdf(
    *,
    html_bytes: bytes | None = None,
    html_content: str = "",
    html_url: str = "",
    page_size: str = "a4",
    orientation: str = "portrait",
    margin: float = 36.0,
    ai_enhance: bool = True,
) -> PdfResult:
    from .conversions_advanced import html_to_pdf_advanced

    return html_to_pdf_advanced(
        html_bytes=html_bytes,
        html_content=html_content,
        html_url=html_url,
        page_size=page_size,
        orientation=orientation,
        margin=margin,
        ai_enhance=ai_enhance,
    )


def pdf_to_pdfa(
    data: bytes,
    level: str = "2b",
    flatten_annotations: bool = True,
) -> PdfResult:
    from .conversions_advanced import pdf_to_pdfa_advanced

    return pdf_to_pdfa_advanced(data, level=level, flatten_annotations=flatten_annotations)


def _find_libreoffice() -> str | None:
    """Locate the LibreOffice (`soffice`) binary across PATH, config, and standard install dirs."""
    from .config import get_settings

    configured = (get_settings().libreoffice_path or "").strip()
    if configured and Path(configured).is_file():
        return configured
    found = shutil.which("soffice") or shutil.which("libreoffice")
    if found:
        return found
    for candidate in (
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
        "/Applications/LibreOffice.app/Contents/MacOS/soffice",
    ):
        if Path(candidate).is_file():
            return candidate
    return None


def get_runtime_capabilities() -> dict[str, Any]:
    """Report live availability of LibreOffice, OCRmyPDF, Tesseract, pytesseract, Ghostscript, veraPDF, pdfplumber, Playwright."""
    from .ai.services.ocr_service import _find_tesseract

    lo = _find_libreoffice()
    tesseract = _find_tesseract()
    gs = shutil.which("gs") or shutil.which("gswin64c") or shutil.which("gswin32c")
    verapdf = shutil.which("verapdf")
    try:
        import ocrmypdf  # noqa: F401

        has_ocrmypdf = True
    except ImportError:
        has_ocrmypdf = False
    try:
        import pytesseract  # noqa: F401

        has_pytesseract = True
    except ImportError:
        has_pytesseract = False
    try:
        import pdfplumber  # noqa: F401

        has_pdfplumber = True
    except ImportError:
        has_pdfplumber = False
    try:
        import playwright  # noqa: F401

        has_playwright = True
    except ImportError:
        has_playwright = False

    return {
        "libreoffice": bool(lo),
        "libreoffice_path": lo,
        "tesseract": bool(tesseract),
        "ocrmypdf": has_ocrmypdf,
        "pytesseract": has_pytesseract,
        "ghostscript": bool(gs),
        "verapdf": bool(verapdf),
        "pdfplumber": has_pdfplumber,
        "playwright": has_playwright,
    }


def office_to_pdf(
    data: bytes,
    extension: str,
    page_size: str = "a4",
    orientation: str = "portrait",
    margin: float = 42,
    sheet_names: list[str] | None = None,
    fit_columns: bool = False,
    fit_page: bool = False,
    slide_ranges: str | None = None,
    ai_enhance: bool = True,
) -> PdfResult:
    from .conversions_advanced import (
        docx_to_pdf_advanced,
        pptx_to_pdf_advanced,
        xlsx_to_pdf_advanced,
    )

    ext = extension.lower()
    # Prefer LibreOffice headless when installed for high-fidelity Office -> PDF rendering
    processed_data = data
    if ext == ".xlsx" and (sheet_names or fit_columns or fit_page or orientation == "landscape"):
        try:
            from openpyxl import load_workbook

            wb = load_workbook(io.BytesIO(data))
            if sheet_names:
                keep = set(sheet_names)
                for name in list(wb.sheetnames):
                    if name not in keep and len(wb.sheetnames) > 1:
                        del wb[name]
            for ws in wb.worksheets:
                ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE if orientation == "landscape" else ws.ORIENTATION_PORTRAIT
                if fit_columns or fit_page:
                    ws.sheet_properties.pageSetUpPr.fitToPage = True
                    ws.page_setup.fitToWidth = 1
                    ws.page_setup.fitToHeight = 1 if fit_page else 0
            buf = io.BytesIO()
            wb.save(buf)
            processed_data = buf.getvalue()
        except Exception:
            processed_data = data

    soffice = _find_libreoffice()
    lo_supported = {".docx", ".doc", ".odt", ".rtf", ".xlsx", ".xls", ".ods", ".pptx", ".ppt", ".odp"}
    if soffice and ext in lo_supported:
        with tempfile.TemporaryDirectory(prefix="paperforge-lo-") as tmpdir:
            tmp_path = Path(tmpdir)
            in_path = tmp_path / f"input{ext}"
            profile_dir = tmp_path / "lo_profile"
            profile_dir.mkdir(exist_ok=True)
            in_path.write_bytes(processed_data)
            try:
                proc = subprocess.run(
                    [
                        soffice,
                        "--headless",
                        "--norestore",
                        "--invisible",
                        "--nolockcheck",
                        f"-env:UserInstallation={profile_dir.as_uri()}",
                        "--convert-to",
                        "pdf",
                        "--outdir",
                        tmpdir,
                        str(in_path),
                    ],
                    capture_output=True,
                    timeout=90,
                    check=False,
                )
                out_path = tmp_path / "input.pdf"
                if proc.returncode == 0 and out_path.exists() and out_path.stat().st_size > 0:
                    rendered_bytes = out_path.read_bytes()
                    if ext in {".ppt", ".pptx", ".odp"} and slide_ranges:
                        src_pdf = _open(rendered_bytes)
                        try:
                            keep_pages = parse_page_ranges(slide_ranges, len(src_pdf))
                            sliced = fitz.open()
                            try:
                                for pg_idx in keep_pages:
                                    sliced.insert_pdf(src_pdf, from_page=pg_idx, to_page=pg_idx)
                                rendered_bytes = sliced.tobytes(garbage=4, deflate=True)
                            finally:
                                sliced.close()
                        finally:
                            src_pdf.close()
                    return PdfResult(
                        rendered_bytes,
                        "converted.pdf",
                        metadata={"engine": "libreoffice", "format": ext},
                    )
            except Exception:
                pass

    if ext == ".docx":
        return docx_to_pdf_advanced(data, page_size=page_size, orientation=orientation, margin=margin, ai_enhance=ai_enhance)
    if ext == ".xlsx":
        return xlsx_to_pdf_advanced(
            data,
            page_size=page_size,
            orientation=orientation,
            margin=margin,
            sheet_names=sheet_names,
            fit_columns=fit_columns,
            fit_page=fit_page,
            ai_enhance=ai_enhance,
        )
    if ext == ".pptx":
        return pptx_to_pdf_advanced(data, slide_ranges=slide_ranges, ai_enhance=ai_enhance)
    raise PdfOperationError(f"Format {ext} requires LibreOffice on the worker host (included in Docker).")


def protect(data: bytes, password: str) -> PdfResult:
    if not password:
        raise PdfOperationError("A password is required")
    document = _open(data)
    try:
        content = document.tobytes(garbage=4, deflate=True, encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw=password, user_pw=password)
        return PdfResult(content, "protected.pdf")
    finally:
        document.close()


def unlock(data: bytes, password: str) -> PdfResult:
    try:
        document = fitz.open(stream=data, filetype="pdf")
        if document.needs_pass and not document.authenticate(password):
            raise PdfOperationError("The supplied password is incorrect")
    except Exception as exc:
        if isinstance(exc, PdfOperationError):
            raise
        raise PdfOperationError("The password could not unlock this PDF") from exc
    try:
        return PdfResult(document.tobytes(garbage=4, deflate=True), "unlocked.pdf")
    finally:
        document.close()


def watermark(
    data: bytes,
    text: str = "",
    opacity: float = 0.22,
    color: str = "#3b4d6b",
    rotation: int = 0,
    position: str = "center",
    page_ranges: str | None = None,
    font_size: int = 44,
    image_base64: str = "",
) -> PdfResult:
    if not text.strip() and not image_base64.strip():
        raise PdfOperationError("Watermark text or image is required")
    document = _open(data)
    try:
        pages = list(range(len(document))) if not page_ranges else parse_page_ranges(page_ranges, len(document))
        rgb = _color(color)
        alpha = max(0.05, min(float(opacity), 1.0))

        img_bytes = None
        if image_base64.strip():
            img_bytes = base64.b64decode(image_base64.split(",")[-1])

        for idx in pages:
            page = document[idx]
            try:
                page.wrap_contents()
            except Exception:
                pass
            rect = page.rect
            if img_bytes:
                w = rect.width * 0.35
                h = rect.height * 0.2
                cx, cy = rect.width / 2, rect.height / 2
                if position == "top-left":
                    box = fitz.Rect(36, 36, 36 + w, 36 + h)
                elif position == "top-right":
                    box = fitz.Rect(rect.width - w - 36, 36, rect.width - 36, 36 + h)
                elif position == "bottom-left":
                    box = fitz.Rect(36, rect.height - h - 36, 36 + w, rect.height - 36)
                elif position == "bottom-right":
                    box = fitz.Rect(rect.width - w - 36, rect.height - h - 36, rect.width - 36, rect.height - 36)
                else:
                    box = fitz.Rect(cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
                page.insert_image(box, stream=img_bytes, keep_proportion=True, overlay=True)
            else:
                shape = page.new_shape()
                fs = max(12, min(int(font_size), 96))
                text_w = fitz.get_text_length(text, fontname="helv", fontsize=fs)
                cx, cy = rect.width / 2, rect.height / 2
                pad_x = 40.0
                pad_y = 48.0
                if position == "top-left":
                    anchor = fitz.Point(pad_x, pad_y + fs)
                elif position == "top-right":
                    anchor = fitz.Point(max(pad_x, rect.width - pad_x - text_w), pad_y + fs)
                elif position == "bottom-left":
                    anchor = fitz.Point(pad_x, rect.height - pad_y)
                elif position == "bottom-right":
                    anchor = fitz.Point(max(pad_x, rect.width - pad_x - text_w), rect.height - pad_y)
                else:
                    anchor = fitz.Point(cx - (text_w / 2.0), cy)
                pivot = fitz.Point(anchor.x + text_w / 2.0, anchor.y - fs * 0.35)
                morph = (pivot, fitz.Matrix(-rotation)) if rotation else None
                shape.insert_text(
                    anchor,
                    text,
                    fontsize=fs,
                    color=rgb,
                    fill_opacity=alpha,
                    morph=morph,
                )
                shape.commit(overlay=True)
        return PdfResult(document.tobytes(garbage=4, deflate=True), "watermarked.pdf")
    finally:
        document.close()


def page_numbers(
    data: bytes,
    start: int = 1,
    position: str = "bottom-center",
    number_format: str = "1",
    start_page: int = 1,
    end_page: int | None = None,
    skip_first: bool = False,
    page_ranges: str | None = None,
    font_family: str = "helv",
    font_size: int = 10,
    color: str = "#374151",
    opacity: float = 1.0,
    margin_x: float = 36,
    margin_y: float = 24,
) -> PdfResult:
    document = _open(data)
    try:
        total = len(document)
        if page_ranges:
            selected = set(parse_page_ranges(page_ranges, total))
        else:
            s_idx = max(0, int(start_page) - 1)
            e_idx = min(total - 1, (int(end_page) - 1) if (end_page is not None and int(end_page) > 0) else (total - 1))
            if s_idx > e_idx:
                raise PdfOperationError(
                    f"Page range ({start_page}-{end_page or total}) is outside this document's pages (1-{total})."
                )
            selected = set(range(s_idx, e_idx + 1))
        if skip_first:
            selected.discard(0)
        if not selected:
            raise PdfOperationError(
                f"No pages selected to number (document has {total} page(s))."
            )

        font_map = {"helv": "helv", "times": "tiro", "cour": "cour"}
        fontname = font_map.get(font_family, "helv")
        rgb = _color(color)
        alpha = max(0.1, min(float(opacity), 1.0))
        fs = max(6, min(int(font_size), 36))

        num = start
        for idx in range(total):
            if idx not in selected:
                continue
            page = document[idx]
            try:
                page.wrap_contents()
            except Exception:
                pass
            if number_format == "01":
                label = f"{num:02d}"
            elif number_format == "page_x":
                label = f"Page {num}"
            elif number_format == "page_x_of_y":
                label = f"Page {num} of {total}"
            else:
                label = str(num)

            rect = page.rect
            text_w = fitz.get_text_length(label, fontname=fontname, fontsize=fs)
            if "left" in position:
                x = float(margin_x)
            elif "right" in position:
                x = max(float(margin_x), rect.width - float(margin_x) - text_w)
            else:
                x = (rect.width - text_w) / 2

            if position.startswith("top"):
                y = float(margin_y) + fs
            else:
                y = rect.height - float(margin_y)

            page.insert_text(
                (x, y),
                label,
                fontsize=fs,
                fontname=fontname,
                color=rgb,
                fill_opacity=alpha,
                overlay=True,
            )
            num += 1

        return PdfResult(document.tobytes(garbage=4, deflate=True), "numbered.pdf")
    finally:
        document.close()


def redact(data: bytes, rectangles: list[dict[str, Any]]) -> PdfResult:
    document = _open(data)
    try:
        for item in rectangles:
            page_number = int(item.get("page", 1)) - 1
            if page_number < 0 or page_number >= len(document):
                continue
            page = document[page_number]
            rect = fitz.Rect(float(item["x"]), float(item["y"]), float(item["x"]) + float(item["width"]), float(item["y"]) + float(item["height"]))
            page.add_redact_annot(rect, fill=(0, 0, 0))
        for page in document:
            page.apply_redactions()
        return PdfResult(document.tobytes(garbage=4, deflate=True), "redacted.pdf")
    finally:
        document.close()


def compare(first: bytes, second: bytes) -> PdfResult:
    a, b = _open(first), _open(second)
    try:
        left = "\n".join(page.get_text() for page in a).splitlines()
        right = "\n".join(page.get_text() for page in b).splitlines()
        diff = "\n".join(difflib.unified_diff(left, right, fromfile="first.pdf", tofile="second.pdf", lineterm=""))
        return PdfResult((diff or "No text differences found.").encode(), "comparison.txt", "text/plain; charset=utf-8")
    finally:
        a.close()
        b.close()


def repair(data: bytes) -> PdfResult:
    document = _open(data)
    try:
        return PdfResult(document.tobytes(garbage=4, deflate=True, clean=True), "repaired.pdf")
    finally:
        document.close()


def ocr_pdf(data: bytes, language: str = "eng", engine: str = "auto") -> PdfResult:
    """Make a scanned PDF searchable using Tesseract (OCRmyPDF or pytesseract fallback).

    ``engine`` may be ``"auto"``, ``"ocrmypdf"``, or ``"tesseract"``.
    """
    from .ai.services.ocr_service import _find_tesseract, _get_paddle_ocr, extract_text_with_ocr
    from .ai_conversion_enhancer import preprocess_image_for_ocr
    from .config import get_settings

    chosen = (engine or get_settings().ocr_engine or "auto").lower().strip()
    tesseract_bin = _find_tesseract()
    has_ocrmypdf = False
    try:
        import ocrmypdf  # noqa: F401

        has_ocrmypdf = bool(tesseract_bin)
    except ImportError:
        has_ocrmypdf = False

    if chosen in {"auto", "ocrmypdf"} and has_ocrmypdf:
        with tempfile.TemporaryDirectory(prefix="paperforge-ocr-") as directory:
            source = Path(directory) / "source.pdf"
            target = Path(directory) / "searchable.pdf"
            source.write_bytes(data)
            try:
                subprocess.run(
                    [sys.executable, "-m", "ocrmypdf", "--force-ocr", "-l", language, str(source), str(target)],
                    check=True,
                    capture_output=True,
                    timeout=300,
                )
                return PdfResult(
                    target.read_bytes(),
                    "searchable.pdf",
                    metadata={"engine": "ocrmypdf", "language": language},
                )
            except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
                if chosen == "ocrmypdf":
                    raise PdfOperationError("OCRmyPDF could not process this document; check Tesseract language packs")

    if chosen == "ocrmypdf" and not has_ocrmypdf:
        raise PdfOperationError("OCRmyPDF + Tesseract is required when engine='ocrmypdf' (included in Docker).")

    if _get_paddle_ocr() is None and not tesseract_bin:
        raise PdfOperationError(
            "OCR requires Tesseract + OCRmyPDF on the worker host (all included in Docker)."
        )

    doc = _open(data)
    try:
        pages_ocr = 0
        for page in doc:
            if len(page.get_text("text").strip()) >= 25:
                continue
            pix = page.get_pixmap(dpi=200, alpha=False)
            cleaned_png, _ = preprocess_image_for_ocr(pix.tobytes("png"))
            ocr_txt, _ = extract_text_with_ocr(cleaned_png, language=language)
            if ocr_txt.strip():
                page.insert_textbox(page.rect, ocr_txt.strip(), fontsize=10, render_mode=3)
                pages_ocr += 1
        return PdfResult(
            doc.tobytes(garbage=4, deflate=True),
            "searchable.pdf",
            metadata={"engine": "tesseract", "ocr_pages": pages_ocr, "language": language},
        )
    finally:
        doc.close()


def organize(
    data: bytes,
    page_order: list[int],
    rotations: dict[str, int] | None = None,
    blank_positions: list[int] | None = None,
) -> PdfResult:
    source = _open(data)
    output = fitz.open()
    try:
        if not page_order and not blank_positions:
            raise PdfOperationError("Page order contains no pages")
        # page_order supports positive 1-based source page numbers, or 0 for a blank A4 page
        for number in page_order:
            if number == 0:
                w, h = (source[0].rect.width, source[0].rect.height) if len(source) else (595, 842)
                output.new_page(width=w, height=h)
            elif 1 <= number <= len(source):
                output.insert_pdf(source, from_page=number - 1, to_page=number - 1)
            else:
                raise PdfOperationError("Page order contains an invalid page number")
        for index, rotation in (rotations or {}).items():
            if 0 <= int(index) < len(output):
                output[int(index)].set_rotation(int(rotation) % 360)
        return PdfResult(output.tobytes(garbage=4, deflate=True), "organized.pdf")
    finally:
        source.close()
        output.close()


def _resolve_font(family: str, bold: bool, italic: bool) -> str:
    if family == "times":
        if bold and italic:
            return "tibi"
        if bold:
            return "tibo"
        if italic:
            return "tiit"
        return "tiro"
    if family == "cour":
        if bold and italic:
            return "cobi"
        if bold:
            return "cobo"
        if italic:
            return "coit"
        return "cour"
    if bold and italic:
        return "hebi"
    if bold:
        return "hebo"
    if italic:
        return "heit"
    return "helv"


def edit(data: bytes, actions: list[dict[str, Any]], page_order: list[int] | None = None, rotations: dict[str, int] | None = None) -> PdfResult:
    if page_order is not None:
        reordered = organize(data, page_order, rotations=rotations).content
        document = _open(reordered)
    else:
        document = _open(data)
        if rotations:
            for idx_str, rot in rotations.items():
                idx = int(idx_str)
                if 0 <= idx < len(document):
                    document[idx].set_rotation(int(rot) % 360)

    try:
        for action in actions:
            page_number = int(action.get("page", 1)) - 1
            if not 0 <= page_number < len(document):
                continue
            page = document[page_number]
            kind = action.get("type")
            opacity = max(0.05, min(float(action.get("opacity", 1.0)), 1.0))
            if kind in {"text", "signature"}:
                fontname = _resolve_font(
                    str(action.get("font_family", "helv")),
                    bool(action.get("bold", False)),
                    bool(action.get("italic", False)),
                )
                shape = page.new_shape()
                shape.insert_text(
                    (float(action["x"]), float(action["y"])),
                    str(action.get("value", "")),
                    fontsize=float(action.get("font_size", 14)),
                    fontname=fontname,
                    color=_color(action.get("color")),
                    fill_opacity=opacity,
                )
                shape.commit()
            elif kind == "highlight":
                annot = page.add_highlight_annot(fitz.Rect(*[float(action[key]) for key in ("x", "y", "x2", "y2")]))
                annot.set_colors(stroke=_color(action.get("color"), (1.0, 0.92, 0.23)))
                annot.set_opacity(opacity)
                annot.update()
            elif kind == "underline":
                annot = page.add_underline_annot(fitz.Rect(*[float(action[key]) for key in ("x", "y", "x2", "y2")]))
                annot.update()
            elif kind == "strikeout":
                annot = page.add_strikeout_annot(fitz.Rect(*[float(action[key]) for key in ("x", "y", "x2", "y2")]))
                annot.update()
            elif kind == "rectangle":
                rect = fitz.Rect(float(action["x"]), float(action["y"]), float(action["x2"]), float(action["y2"]))
                fill_c = _color(action["fill_color"]) if action.get("fill_color") else None
                shape = page.new_shape()
                shape.draw_rect(rect)
                shape.finish(
                    color=_color(action.get("color")),
                    fill=fill_c,
                    width=float(action.get("width", 2)),
                    stroke_opacity=opacity,
                    fill_opacity=opacity,
                )
                shape.commit()
            elif kind == "circle":
                rect = fitz.Rect(float(action["x"]), float(action["y"]), float(action["x2"]), float(action["y2"]))
                fill_c = _color(action["fill_color"]) if action.get("fill_color") else None
                shape = page.new_shape()
                shape.draw_oval(rect)
                shape.finish(
                    color=_color(action.get("color")),
                    fill=fill_c,
                    width=float(action.get("width", 2)),
                    stroke_opacity=opacity,
                    fill_opacity=opacity,
                )
                shape.commit()
            elif kind == "line":
                shape = page.new_shape()
                shape.draw_line((float(action["x"]), float(action["y"])), (float(action["x2"]), float(action["y2"])))
                shape.finish(color=_color(action.get("color")), width=float(action.get("width", 2)), stroke_opacity=opacity)
                shape.commit()
            elif kind == "freehand":
                pts = action.get("points") or []
                if len(pts) >= 2:
                    shape = page.new_shape()
                    shape.draw_polyline([fitz.Point(float(pt[0]), float(pt[1])) for pt in pts])
                    shape.finish(color=_color(action.get("color")), width=float(action.get("width", 2)), stroke_opacity=opacity)
                    shape.commit()
            elif kind == "image":
                raw = base64.b64decode(str(action.get("data", "")).split(",")[-1])
                page.insert_image(fitz.Rect(float(action["x"]), float(action["y"]), float(action["x2"]), float(action["y2"])), stream=raw)
        return PdfResult(document.tobytes(garbage=4, deflate=True), "edited.pdf")
    finally:
        document.close()


def preview_edit_page(
    data: bytes,
    actions: list[dict[str, Any]],
    page_number: int = 1,
    dpi: int = 150,
    page_order: list[int] | None = None,
    rotations: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Render both the original source page and the edited output page for Before/After preview."""
    edited_bytes = edit(data, actions, page_order=page_order, rotations=rotations).content
    edited_render = render_pdf_page(edited_bytes, page_number=page_number, dpi=dpi)

    # Determine matching original source page if available
    orig_image: str | None = None
    source_page = page_number
    if page_order is not None and 0 <= page_number - 1 < len(page_order):
        source_page = page_order[page_number - 1]
    if source_page >= 1:
        try:
            orig_render = render_pdf_page(data, page_number=source_page, dpi=dpi)
            orig_image = orig_render["image"]
        except Exception:
            orig_image = None

    return {
        "page": edited_render["page"],
        "page_count": edited_render["page_count"],
        "width": edited_render["width"],
        "height": edited_render["height"],
        "edited_image": edited_render["image"],
        "original_image": orig_image,
        "source_page": source_page,
    }
