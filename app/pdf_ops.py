from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass, field
from typing import Any

import pymupdf as fitz


class PdfOperationError(ValueError):
    pass


@dataclass(frozen=True)
class PdfResult:
    content: bytes
    filename: str
    media_type: str = "application/pdf"
    metadata: dict[str, Any] = field(default_factory=dict)


def _open(data: bytes) -> fitz.Document:
    try:
        return fitz.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise PdfOperationError("The uploaded file is not a readable PDF") from exc


def merge(files: list[bytes]) -> PdfResult:
    if len(files) < 2:
        raise PdfOperationError("Merge requires at least two PDF files")
    output = fitz.open()
    try:
        for data in files:
            source = _open(data)
            output.insert_pdf(source)
            source.close()
        return PdfResult(output.tobytes(garbage=4, deflate=True), "merged.pdf")
    finally:
        output.close()


def parse_page_ranges(value: str, page_count: int) -> list[int]:
    return [page for group in parse_page_groups(value, page_count) for page in group]


def parse_page_groups(value: str, page_count: int) -> list[list[int]]:
    groups: list[list[int]] = []
    for part in value.split(","):
        part = part.strip()
        if not part:
            continue
        match = re.fullmatch(r"(\d+)(?:-(\d+))?", part)
        if not match:
            raise PdfOperationError(f"Invalid page range: {part}")
        start = int(match.group(1))
        end = int(match.group(2) or start)
        if start < 1 or end < start or end > page_count:
            raise PdfOperationError(f"Page range {part} is outside 1-{page_count}")
        groups.append(list(range(start - 1, end)))
    if not groups:
        raise PdfOperationError("Provide at least one page")
    return groups


def split(data: bytes, ranges: str | None = None, every_page: bool = False, merge_ranges: bool = False) -> list[PdfResult]:
    source = _open(data)
    try:
        if every_page:
            groups = [[page] for page in range(len(source))]
        elif ranges:
            groups = parse_page_groups(ranges, len(source))
        else:
            raise PdfOperationError("Provide ranges or set every_page=true")

        if merge_ranges and not every_page:
            output = fitz.open()
            try:
                for group in groups:
                    output.insert_pdf(source, from_page=group[0], to_page=group[-1])
                return [PdfResult(output.tobytes(garbage=4, deflate=True), "extracted-pages.pdf")]
            finally:
                output.close()

        results: list[PdfResult] = []
        for index, group in enumerate(groups, start=1):
            output = fitz.open()
            try:
                output.insert_pdf(source, from_page=group[0], to_page=group[-1])
                results.append(PdfResult(output.tobytes(garbage=4, deflate=True), f"split-{index}.pdf"))
            finally:
                output.close()
        return results
    finally:
        source.close()


def rotate(
    data: bytes,
    degrees: int = 90,
    page_numbers: str | None = None,
    per_page_rotations: dict[str, int] | None = None,
) -> PdfResult:
    if degrees % 90:
        raise PdfOperationError("Rotation must be a multiple of 90 degrees")
    document = _open(data)
    try:
        if per_page_rotations:
            for page_str, deg in per_page_rotations.items():
                idx = int(page_str) - 1
                if 0 <= idx < len(document) and deg % 90 == 0:
                    page = document[idx]
                    page.set_rotation((page.rotation + int(deg)) % 360)
        else:
            pages = set(range(len(document))) if not page_numbers else set(parse_page_ranges(page_numbers, len(document)))
            for number in pages:
                page = document[number]
                page.set_rotation((page.rotation + degrees) % 360)
        return PdfResult(document.tobytes(garbage=4, deflate=True), "rotated.pdf")
    finally:
        document.close()


def compress(
    data: bytes,
    quality: str = "recommended",
    target_dpi: int | None = None,
    jpeg_quality: int | None = None,
    strip_streams: bool = True,
) -> PdfResult:
    if quality not in {"low", "recommended", "high"}:
        raise PdfOperationError("Unknown compression profile")
    document = _open(data)
    try:
        if target_dpi is not None or jpeg_quality is not None:
            dpi = max(48, min(int(target_dpi or 144), 300))
            jq = max(20, min(int(jpeg_quality or 75), 98))
            try:
                document.rewrite_images(dpi_threshold=dpi + 20, dpi_target=dpi, quality=jq)
            except Exception:
                pass
        elif quality in {"recommended", "high"}:
            # Downsample oversized embedded images safely for real size reduction
            dpi = 96 if quality == "high" else 144
            jq = 55 if quality == "high" else 75
            try:
                document.rewrite_images(dpi_threshold=dpi + 20, dpi_target=dpi, quality=jq)
            except Exception:
                pass
        garbage_level = 4 if strip_streams else 2
        return PdfResult(document.tobytes(garbage=garbage_level, deflate=True, clean=strip_streams), "compressed.pdf")
    finally:
        document.close()


def extract_text(data: bytes) -> tuple[str, int]:
    document = _open(data)
    try:
        return "\n\n".join(page.get_text() for page in document), len(document)
    finally:
        document.close()


def metadata(data: bytes) -> dict[str, object]:
    document = _open(data)
    try:
        return {"page_count": len(document), "metadata": document.metadata or {}}
    finally:
        document.close()


def images_zip(data: bytes) -> PdfResult:
    document = _open(data)
    archive = io.BytesIO()
    try:
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zipped:
            counter = 0
            for page_number, page in enumerate(document, start=1):
                for image_number, image in enumerate(page.get_images(full=True), start=1):
                    counter += 1
                    image_data = document.extract_image(image[0])
                    zipped.writestr(
                        f"page-{page_number}-image-{image_number}.{image_data['ext']}", image_data["image"]
                    )
            if not counter:
                raise PdfOperationError("No embedded images were found")
        return PdfResult(archive.getvalue(), "extracted-images.zip", "application/zip")
    finally:
        document.close()
