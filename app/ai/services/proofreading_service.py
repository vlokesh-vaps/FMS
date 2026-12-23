from __future__ import annotations

import re
import uuid
from typing import Any

from ..agents.llm_provider import invoke_llm_json
from ..config import AISettings
from ..schemas import ProofreadExportItem
from .document_parser import ParsedDocument, build_docx_bytes, build_pdf_bytes


def _heuristic_proofread(text: str) -> list[dict[str, Any]]:
    """Lightweight deterministic grammar/spacing/typos check when LLM is offline."""
    suggestions: list[dict[str, Any]] = []
    common_fixes = {
        "teh": "the",
        "recieve": "receive",
        "seperate": "separate",
        "occured": "occurred",
        "definately": "definitely",
        "managment": "management",
        "accomodate": "accommodate",
        "untill": "until",
    }
    for para in text.splitlines():
        line = para.strip()
        if not line:
            continue
        fixed = re.sub(r"\s{2,}", " ", line)
        for wrong, right in common_fixes.items():
            fixed = re.sub(rf"\b{wrong}\b", right, fixed, flags=re.IGNORECASE)
        if fixed != line:
            suggestions.append(
                {
                    "id": str(uuid.uuid4())[:8],
                    "original": line,
                    "corrected": fixed,
                    "category": "spelling_formatting",
                    "reason": "Corrected spacing or common spelling error.",
                }
            )
    return suggestions


def proofread_document(
    parsed_doc: ParsedDocument,
    tone: str,
    settings: AISettings,
) -> dict[str, Any]:
    """Analyze document for grammar, spelling, punctuation, and tone improvements."""
    original_text = "\n\n".join(parsed_doc.all_paragraphs) or parsed_doc.full_text
    sys_prompt = (
        f"You are an expert editor specializing in {tone} English. "
        "Review the text for grammar, spelling, punctuation, and sentence restructuring. "
        "Preserve all factual numbers, names, and dates. "
        "Return JSON with keys: corrected_text (string), suggestions (array of "
        "{id, original, corrected, category, reason})."
    )
    user_prompt = f"Tone: {tone}\n\nText:\n{original_text[:24000]}"
    parsed, provider = invoke_llm_json(sys_prompt, user_prompt, settings=settings)

    if parsed and isinstance(parsed.get("suggestions"), list):
        suggestions = [
            {
                "id": str(item.get("id") or uuid.uuid4().hex[:8]),
                "original": str(item.get("original", "")),
                "corrected": str(item.get("corrected", "")),
                "category": str(item.get("category", "grammar")),
                "reason": str(item.get("reason", "")),
            }
            for item in parsed["suggestions"]
            if isinstance(item, dict) and item.get("original") and item.get("corrected")
        ]
        corrected_text = str(parsed.get("corrected_text") or original_text)
    else:
        suggestions = _heuristic_proofread(original_text)
        corrected_text = original_text
        for s in suggestions:
            corrected_text = corrected_text.replace(s["original"], s["corrected"], 1)
        provider = "deterministic-fallback"

    return {
        "filename": parsed_doc.filename,
        "tone": tone,
        "original_text": original_text,
        "corrected_text": corrected_text,
        "suggestion_count": len(suggestions),
        "suggestions": suggestions,
        "provider": provider,
    }


def export_proofread_document(
    original_text: str,
    suggestions: list[ProofreadExportItem],
    output_format: str,
    title: str,
) -> tuple[bytes, str, str]:
    """Apply accepted suggestions and export clean DOCX or PDF."""
    final_text = original_text
    for item in suggestions:
        if item.accepted and item.original in final_text:
            final_text = final_text.replace(item.original, item.corrected, 1)

    paragraphs = [p.strip() for p in final_text.split("\n\n") if p.strip()]
    if output_format == "pdf":
        return build_pdf_bytes(title, paragraphs), "proofread_corrected.pdf", "application/pdf"
    return (
        build_docx_bytes(title, paragraphs),
        "proofread_corrected.docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
