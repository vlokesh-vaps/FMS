from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from typing import Any

import pymupdf as fitz  # PyMuPDF
from docx import Document as DocxDocument
from openpyxl import Workbook

from .ocr_service import extract_text_with_ocr


@dataclass
class ParsedPage:
    page_number: int
    text: str
    paragraphs: list[str] = field(default_factory=list)
    tables: list[list[list[str]]] = field(default_factory=list)
    ocr_used: bool = False
    ocr_confidence: float | None = None


@dataclass
class ParsedDocument:
    filename: str
    file_type: str
    pages: list[ParsedPage] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def full_text(self) -> str:
        return "\n\n".join(
            f"[Page {p.page_number}]\n{p.text}" for p in self.pages if p.text.strip()
        )

    @property
    def all_paragraphs(self) -> list[str]:
        items: list[str] = []
        for p in self.pages:
            items.extend([para for para in p.paragraphs if para.strip()])
        return items

    @property
    def all_tables(self) -> list[list[list[str]]]:
        tables: list[list[list[str]]] = []
        for p in self.pages:
            tables.extend(p.tables)
        return tables


def parse_document(data: bytes, filename: str, ext: str, enable_ocr: bool = True) -> ParsedDocument:
    """Parse PDF, DOCX, or image into structured pages, paragraphs, and tables."""
    ext = ext.lower()
    if ext == ".pdf":
        return _parse_pdf(data, filename, enable_ocr=enable_ocr)
    if ext == ".docx":
        return _parse_docx(data, filename)
    if ext in {".png", ".jpg", ".jpeg", ".tif", ".tiff"}:
        return _parse_image(data, filename)
    raise ValueError(f"Unsupported file type: {ext}")


def _parse_pdf(data: bytes, filename: str, enable_ocr: bool = True) -> ParsedDocument:
    pages: list[ParsedPage] = []
    meta: dict[str, Any] = {}
    with fitz.open(stream=data, filetype="pdf") as doc:
        meta = dict(doc.metadata or {})
        for idx, page in enumerate(doc, start=1):
            text = page.get_text("text") or ""
            ocr_used = False
            ocr_conf: float | None = None
            if enable_ocr and len(text.strip()) < 25:
                pix = page.get_pixmap(dpi=200)
                ocr_text, conf = extract_text_with_ocr(pix.tobytes("png"))
                if ocr_text.strip():
                    text = ocr_text
                    ocr_used = True
                    ocr_conf = conf
            paragraphs = [line.strip() for line in text.splitlines() if line.strip()]
            tables: list[list[list[str]]] = []
            try:
                found = page.find_tables()
                for tbl in getattr(found, "tables", []):
                    extracted = tbl.extract()
                    if extracted:
                        tables.append([[str(cell or "").strip() for cell in row] for row in extracted])
            except Exception:
                pass
            pages.append(
                ParsedPage(
                    page_number=idx,
                    text=text.strip(),
                    paragraphs=paragraphs,
                    tables=tables,
                    ocr_used=ocr_used,
                    ocr_confidence=ocr_conf,
                )
            )
    return ParsedDocument(filename=filename, file_type="pdf", pages=pages, metadata=meta)


def _parse_docx(data: bytes, filename: str) -> ParsedDocument:
    doc = DocxDocument(io.BytesIO(data))
    paragraphs = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    tables: list[list[list[str]]] = []
    for tbl in doc.tables:
        rows = [[cell.text.strip() for cell in row.cells] for row in tbl.rows]
        if rows:
            tables.append(rows)
    full = "\n".join(paragraphs)
    for tbl in tables:
        full += "\n" + "\n".join(" | ".join(r) for r in tbl)
    page = ParsedPage(page_number=1, text=full.strip(), paragraphs=paragraphs, tables=tables)
    return ParsedDocument(filename=filename, file_type="docx", pages=[page], metadata={})


def _parse_image(data: bytes, filename: str) -> ParsedDocument:
    ocr_text, conf = extract_text_with_ocr(data)
    paragraphs = [line.strip() for line in ocr_text.splitlines() if line.strip()]
    page = ParsedPage(
        page_number=1,
        text=ocr_text.strip(),
        paragraphs=paragraphs,
        ocr_used=True,
        ocr_confidence=conf,
    )
    return ParsedDocument(filename=filename, file_type="image", pages=[page], metadata={})


from ...validation import sanitize_sheet_title, sanitize_xml_text


def build_docx_bytes(title: str, paragraphs: list[str]) -> bytes:
    """Build a clean DOCX document from title and paragraphs."""
    doc = DocxDocument()
    clean_title = sanitize_xml_text(title)
    if clean_title:
        doc.add_heading(clean_title, level=1)
    for para in paragraphs:
        clean_para = sanitize_xml_text(para)
        if clean_para.strip():
            doc.add_paragraph(clean_para)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def build_pdf_bytes(title: str, paragraphs: list[str]) -> bytes:
    """Build a clean, paginated A4 PDF document using PyMuPDF."""
    doc = fitz.open()
    margin = 50
    page_w, page_h = 595, 842  # A4
    y = margin

    def new_page():
        nonlocal y
        p = doc.new_page(width=page_w, height=page_h)
        y = margin
        return p

    page = new_page()
    if title:
        rect = fitz.Rect(margin, y, page_w - margin, y + 40)
        page.insert_textbox(rect, title, fontsize=16, fontname="helv", color=(0.08, 0.12, 0.2))
        y += 42

    for para in paragraphs:
        text = para.strip()
        if not text:
            continue
        lines = max(1, (len(text) // 78) + text.count("\n") + 1)
        needed = lines * 16 + 10
        if y + needed > page_h - margin:
            page = new_page()
        rect = fitz.Rect(margin, y, page_w - margin, page_h - margin)
        rc = page.insert_textbox(rect, text, fontsize=10.5, fontname="helv", color=(0.15, 0.18, 0.22))
        if rc < 0:
            page = new_page()
            rect = fitz.Rect(margin, y, page_w - margin, page_h - margin)
            page.insert_textbox(rect, text, fontsize=10.5, fontname="helv", color=(0.15, 0.18, 0.22))
        y += min(needed, 140)

    out = doc.tobytes()
    doc.close()
    return out


def build_xlsx_bytes(headers: list[str], rows: list[list[Any]], sheet_name: str = "Extracted Data") -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = sanitize_sheet_title(sheet_name, fallback="Extracted Data")
    ws.append([sanitize_xml_text(h) for h in headers])
    for row in rows:
        ws.append([sanitize_xml_text(v) for v in row])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_csv_bytes(headers: list[str], rows: list[list[Any]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    for row in rows:
        writer.writerow([("" if v is None else str(v)) for v in row])
    return buf.getvalue().encode("utf-8-sig")
