from __future__ import annotations

from typing import Any

from ..agents.llm_provider import invoke_llm_json
from ..config import AISettings
from .document_parser import ParsedDocument

_KEYWORD_TAXONOMY = [
    (["invoice", "gst", "tax", "amount due", "bill to", "purchase order"], "Invoice / Financial", "Finance", "Accounts Payable", "Invoices", "/Finance/Invoices"),
    (["offer letter", "appointment", "employee", "salary", "hr", "resignation", "leave"], "HR Document", "Human Resources", "Employee Records", "Personnel", "/HR/Employee_Records"),
    (["agreement", "contract", "indemnity", "nda", "clause", "hereby", "party"], "Legal Agreement", "Legal", "Contracts", "Agreements", "/Legal/Contracts"),
    (["circular", "notice", "memorandum", "minutes", "meeting", "resolved"], "Administrative Notice", "Administration", "Governance", "Circulars", "/Admin/Circulars"),
    (["aadhaar", "pan", "kyc", "passport", "identity"], "KYC / Identity", "Compliance", "Verification", "Identity", "/Compliance/KYC"),
]


def _heuristic_classify(parsed_doc: ParsedDocument) -> dict[str, Any]:
    lower = parsed_doc.full_text.lower()
    best_match = None
    best_hits = 0
    matched_tags: list[str] = []

    for keywords, doc_type, dept, cat, subcat, folder in _KEYWORD_TAXONOMY:
        hits = [kw for kw in keywords if kw in lower]
        if len(hits) > best_hits:
            best_hits = len(hits)
            best_match = (doc_type, dept, cat, subcat, folder)
            matched_tags = hits[:5]

    if best_match:
        doc_type, dept, cat, subcat, folder = best_match
        conf = min(0.92, 0.55 + 0.1 * best_hits)
    else:
        doc_type, dept, cat, subcat, folder = ("General Document", "Operations", "General", "Uncategorized", "/Operations/General")
        conf = 0.45

    return {
        "filename": parsed_doc.filename,
        "document_type": doc_type,
        "department": dept,
        "category": cat,
        "subcategory": subcat,
        "tags": matched_tags or ["document"],
        "recommended_folder": folder,
        "confidence": round(conf, 2),
        "requires_manual_review": conf < 0.75,
        "auto_moved_in_fms": False,
        "provider": "deterministic-fallback",
    }


def classify_document(parsed_doc: ParsedDocument, settings: AISettings) -> dict[str, Any]:
    """Classify document type, department, category, tags, and folder (read-only, never moves FMS files)."""
    sys_prompt = (
        "You are an enterprise document classification engine for an institutional File Management System. "
        "Classify the document without inventing facts. "
        "Return JSON with keys: document_type, department, category, subcategory, "
        "tags (array of strings), recommended_folder (string), confidence (0.0-1.0)."
    )
    user_prompt = f"Filename: {parsed_doc.filename}\n\nDocument Excerpt:\n{parsed_doc.full_text[:16000]}"
    parsed, provider = invoke_llm_json(sys_prompt, user_prompt, settings=settings)

    if parsed and parsed.get("document_type"):
        conf = float(parsed.get("confidence", 0.8))
        return {
            "filename": parsed_doc.filename,
            "document_type": str(parsed.get("document_type")),
            "department": str(parsed.get("department", "General")),
            "category": str(parsed.get("category", "General")),
            "subcategory": str(parsed.get("subcategory", "Standard")),
            "tags": [str(t) for t in (parsed.get("tags") or [])[:8]],
            "recommended_folder": str(parsed.get("recommended_folder", "/General")),
            "confidence": round(conf, 2),
            "requires_manual_review": conf < 0.75,
            "auto_moved_in_fms": False,
            "provider": provider,
        }

    return _heuristic_classify(parsed_doc)
