from __future__ import annotations

import re
import uuid
from typing import Any

import pymupdf as fitz  # PyMuPDF

from ..agents.llm_provider import invoke_llm_json
from ..config import AISettings
from .document_parser import ParsedDocument

# Indian & enterprise PII regex patterns
AADHAAR_RE = re.compile(r"\b[2-9]\d{3}[\s-]?\d{4}[\s-]?\d{4}\b")
PAN_RE = re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")
IFSC_RE = re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE_RE = re.compile(r"(?:\+91[\s-]?)?\b[6-9]\d{9}\b|\+\d{1,3}[\s-]?\d{6,12}")
BANK_ACCT_RE = re.compile(r"\b\d{9,18}\b")

# Verhoeff checksum tables for Aadhaar validation
_D_TABLE = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
    [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
    [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
    [4, 0, 1, 2, 3, 9, 5, 6, 7, 8],
    [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2],
    [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
    [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
    [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_P_TABLE = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
    [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
    [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
    [9, 4, 5, 3, 1, 2, 6, 8, 7, 0],
    [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5],
    [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]


def _verhoeff_valid(number_str: str) -> bool:
    digits = re.sub(r"\D", "", number_str)
    if len(digits) != 12:
        return False
    c = 0
    for idx, ch in enumerate(reversed(digits)):
        c = _D_TABLE[c][_P_TABLE[idx % 8][int(ch)]]
    return c == 0


def _mask_preview(value: str) -> str:
    if len(value) <= 4:
        return "****"
    return f"{value[:2]}{'*' * (len(value) - 4)}{value[-2:]}"


def detect_sensitive_data(
    parsed_doc: ParsedDocument,
    custom_patterns: list[str],
    settings: AISettings,
) -> dict[str, Any]:
    """Detect Aadhaar, PAN, phone, email, bank account, IFSC, addresses, and custom patterns."""
    findings: list[dict[str, Any]] = []
    seen: set[tuple[str, str, int]] = set()

    def add_finding(category: str, raw_text: str, page: int, confidence: float) -> None:
        val = raw_text.strip()
        if not val:
            return
        key = (category, val, page)
        if key in seen:
            return
        seen.add(key)
        findings.append(
            {
                "id": uuid.uuid4().hex[:8],
                "category": category,
                "text": val,
                "masked_preview": _mask_preview(val),
                "page": page,
                "confidence": confidence,
                "redact": True,
            }
        )

    for page in parsed_doc.pages:
        text = page.text
        for m in AADHAAR_RE.findall(text):
            conf = 0.99 if _verhoeff_valid(m) else 0.78
            add_finding("aadhaar", m, page.page_number, conf)
        for m in PAN_RE.findall(text):
            add_finding("pan", m, page.page_number, 0.98)
        for m in IFSC_RE.findall(text):
            add_finding("ifsc", m, page.page_number, 0.97)
        for m in EMAIL_RE.findall(text):
            add_finding("email", m, page.page_number, 0.98)
        for m in PHONE_RE.findall(text):
            add_finding("phone", m, page.page_number, 0.92)
        for m in BANK_ACCT_RE.findall(text):
            if not AADHAAR_RE.fullmatch(m) and len(m) >= 9:
                # Only flag bank account if context mentions bank/account/a/c
                idx = text.find(m)
                ctx = text[max(0, idx - 40) : idx + len(m) + 20].lower()
                if any(w in ctx for w in ("account", "acct", "a/c", "bank", "ifsc")):
                    add_finding("bank_account", m, page.page_number, 0.9)

        for pat in custom_patterns:
            pat = pat.strip()
            if not pat:
                continue
            try:
                regex = re.compile(pat, re.IGNORECASE)
                for m in regex.findall(text):
                    val = m if isinstance(m, str) else " ".join(m)
                    add_finding("custom_pattern", val, page.page_number, 0.95)
            except re.error:
                for m in re.findall(re.escape(pat), text, re.IGNORECASE):
                    add_finding("custom_term", m, page.page_number, 0.95)

    # Optional LLM pass for contextual addresses & personal identifiers
    parsed, provider = invoke_llm_json(
        "Identify sensitive personal addresses or government identifiers in the text. "
        "Return JSON with key 'entities': array of {category ('address'|'identifier'), text, page}. "
        "Only return exact substrings present in the text.",
        parsed_doc.full_text[:14000],
        settings=settings,
    )
    if parsed and isinstance(parsed.get("entities"), list):
        for ent in parsed["entities"]:
            if isinstance(ent, dict) and ent.get("text"):
                txt = str(ent["text"]).strip()
                if len(txt) >= 6 and txt in parsed_doc.full_text:
                    add_finding(str(ent.get("category", "identifier")), txt, int(ent.get("page") or 1), 0.85)
    else:
        provider = "deterministic-regex"

    return {
        "filename": parsed_doc.filename,
        "total_findings": len(findings),
        "findings": findings,
        "provider": provider,
    }


def apply_permanent_pdf_redaction(
    pdf_bytes: bytes,
    terms_to_redact: list[str],
) -> tuple[bytes, dict[str, Any]]:
    """Permanently redact text from PDF (content stream, annotations, metadata) and verify removal."""
    unique_terms = [t.strip() for t in dict.fromkeys(terms_to_redact) if t and t.strip()]
    redacted_instances = 0

    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        for page in doc:
            page_hits = 0
            for term in unique_terms:
                rects = page.search_for(term)
                for rect in rects:
                    page.add_redact_annot(rect, fill=(0, 0, 0))
                    page_hits += 1
            if page_hits > 0:
                page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_REMOVE)
                redacted_instances += page_hits

        # Scrub metadata & XML XMP metadata so no sensitive info leaks via properties
        doc.set_metadata(
            {"author": "", "title": "", "subject": "", "keywords": "", "creator": "", "producer": ""}
        )
        try:
            doc.del_xml_metadata()
        except Exception:
            pass

        sanitized_bytes = doc.tobytes(garbage=4, deflate=True, clean=True)

    # Mandatory verification pass: re-open sanitized PDF and confirm 0 occurrences remain
    remaining_terms: list[str] = []
    with fitz.open(stream=sanitized_bytes, filetype="pdf") as verify_doc:
        extracted_text = "\n".join(p.get_text("text") or "" for p in verify_doc)
        for term in unique_terms:
            if term in extracted_text:
                remaining_terms.append(term)
        meta = verify_doc.metadata or {}
        sensitive_meta_keys = ("author", "title", "subject", "keywords", "creator")
        metadata_scrubbed = not any(meta.get(k) for k in sensitive_meta_keys)

    verification = {
        "verified_permanent": len(remaining_terms) == 0,
        "redacted_instances": redacted_instances,
        "remaining_occurrences": len(remaining_terms),
        "metadata_scrubbed": metadata_scrubbed,
    }
    return sanitized_bytes, verification
