from __future__ import annotations

import json
import re
from typing import Any

from ..agents.llm_provider import invoke_llm_json
from ..config import AISettings
from .document_parser import ParsedDocument, build_csv_bytes, build_xlsx_bytes

EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE_RE = re.compile(r"(?:\+?\d{1,3}[\s-]?)?(?:\(?\d{3,5}\)?[\s-]?)?\d{6,10}")
DATE_RE = re.compile(
    r"\b(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2}|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4})\b",
    re.IGNORECASE,
)
AMOUNT_RE = re.compile(r"(?:₹|INR|USD|\$|EUR|€)\s?[0-9,]+(?:\.[0-9]{1,2})?")


def _regex_extract_records(parsed_doc: ParsedDocument, template_fields: list[str]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for page in parsed_doc.pages:
        text = page.text
        conf = page.ocr_confidence if page.ocr_used and page.ocr_confidence is not None else 0.96
        for match in EMAIL_RE.findall(text):
            records.append({"field": "email", "value": match, "page": page.page_number, "confidence": conf})
        for match in DATE_RE.findall(text):
            records.append({"field": "date", "value": match, "page": page.page_number, "confidence": conf})
        for match in AMOUNT_RE.findall(text):
            records.append({"field": "amount", "value": match, "page": page.page_number, "confidence": conf})
        for match in PHONE_RE.findall(text):
            digits = re.sub(r"\D", "", match)
            if 10 <= len(digits) <= 13:
                records.append({"field": "phone", "value": match.strip(), "page": page.page_number, "confidence": conf})
        for field_name in template_fields:
            pattern = re.compile(rf"{re.escape(field_name)}\s*[:\-]\s*([^\n]+)", re.IGNORECASE)
            for m in pattern.findall(text):
                records.append(
                    {"field": field_name, "value": m.strip(), "page": page.page_number, "confidence": round(conf * 0.95, 3)}
                )
    return records


def extract_document_data(
    parsed_doc: ParsedDocument,
    template_type: str,
    custom_fields: list[str],
    settings: AISettings,
) -> tuple[dict[str, Any], bytes, bytes, bytes]:
    """Extract structured entities with source page & confidence. Never invents missing values."""
    deterministic_records = _regex_extract_records(parsed_doc, custom_fields)

    fields_desc = ", ".join(custom_fields) if custom_fields else (
        "names, dates, amounts, email, phone, invoice_number, vendor_name, employee_id, department"
    )
    sys_prompt = (
        "You are a precision data extraction engine. Extract ONLY values explicitly present in the document. "
        "NEVER invent or guess missing values; omit or set null if absent. "
        "Return JSON with key 'records': array of {field, value, page, confidence (0.0-1.0)}."
    )
    user_prompt = (
        f"Template: {template_type}\nTarget fields: {fields_desc}\n"
        f"Filename: {parsed_doc.filename}\n\nDocument:\n{parsed_doc.full_text[:24000]}"
    )
    parsed, provider = invoke_llm_json(sys_prompt, user_prompt, settings=settings)

    records = list(deterministic_records)
    if parsed and isinstance(parsed.get("records"), list):
        seen = {(r["field"].lower(), str(r["value"]).strip()) for r in records}
        for item in parsed["records"]:
            if not isinstance(item, dict) or item.get("value") in (None, "", "null"):
                continue
            key = (str(item.get("field", "field")).lower(), str(item["value"]).strip())
            if key not in seen:
                seen.add(key)
                records.append(
                    {
                        "field": str(item.get("field", "field")),
                        "value": str(item["value"]),
                        "page": int(item.get("page") or 1),
                        "confidence": float(item.get("confidence") or 0.85),
                    }
                )
    else:
        provider = "deterministic-fallback"

    result = {
        "filename": parsed_doc.filename,
        "template_type": template_type,
        "ocr_used": any(p.ocr_used for p in parsed_doc.pages),
        "total_records": len(records),
        "records": records,
        "provider": provider,
    }

    headers = ["Filename", "Field", "Value", "Source Page", "Confidence"]
    rows = [[parsed_doc.filename, r["field"], r["value"], r["page"], r["confidence"]] for r in records]
    xlsx_bytes = build_xlsx_bytes(headers, rows, sheet_name="Extracted Data")
    csv_bytes = build_csv_bytes(headers, rows)
    json_bytes = json.dumps(result, indent=2, ensure_ascii=False).encode("utf-8")
    return result, xlsx_bytes, csv_bytes, json_bytes
