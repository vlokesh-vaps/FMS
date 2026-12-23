from __future__ import annotations

from typing import Any

from ..agents.llm_provider import invoke_llm_json
from ..config import AISettings
from .document_parser import build_docx_bytes, build_pdf_bytes

TEMPLATE_SCAFFOLDS: dict[str, str] = {
    "letter": "Subject: [SUBJECT]\n\nDate: [DATE]\nTo: [RECIPIENT NAME / DESIGNATION]\n\nDear [RECIPIENT],\n\n{body}\n\nSincerely,\n[AUTHORIZED SIGNATORY NAME]\n[DESIGNATION]\n[ORGANIZATION NAME]",
    "notice": "OFFICIAL NOTICE\nRef No: [REFERENCE NUMBER]\nDate: [DATE]\n\n{body}\n\nIssued by:\n[ISSUING AUTHORITY]\n[DEPARTMENT / ORGANIZATION]",
    "circular": "CIRCULAR\nCircular No: [CIRCULAR NUMBER]\nDate: [DATE]\nDistribution: [TARGET AUDIENCE]\n\n{body}\n\nApproved by:\n[APPROVING AUTHORITY]",
    "report": "BUSINESS REPORT\nTitle: {title}\nPrepared by: [AUTHOR / DEPARTMENT]\nDate: [DATE]\n\n{body}",
    "minutes": "MEETING MINUTES\nMeeting Title: {title}\nDate & Time: [DATE / TIME]\nAttendees: [ATTENDEE LIST]\n\n{body}\n\nRecorded by: [SECRETARY / COORDINATOR]",
    "hr": "HR COMMUNICATION\nEmployee Name: [EMPLOYEE NAME]\nEmployee ID: [EMPLOYEE ID]\nDate: [DATE]\n\n{body}\n\nHR Department\n[ORGANIZATION NAME]",
    "policy": "POLICY / AGREEMENT\nDocument Title: {title}\nEffective Date: [EFFECTIVE DATE]\nVersion: [VERSION]\n\n{body}\n\nAuthorized Signatory: [SIGNATURE PLACEHOLDER]",
}


def generate_document_draft(
    document_type: str,
    instructions: str,
    template_name: str,
    tone: str,
    context_details: str,
    settings: AISettings,
) -> dict[str, Any]:
    """Generate a structured draft document without fabricating company info, approvals, or signatures."""
    sys_prompt = (
        f"You are an enterprise document drafting assistant writing in a {tone} tone. "
        "Draft the requested document strictly following the user's instructions and provided context. "
        "CRITICAL: NEVER fabricate company names, registration numbers, approval signatures, dates, or legal identifiers "
        "that were not provided — use clear bracketed placeholders like [COMPANY NAME], [DATE], [APPROVAL SIGNATURE] instead. "
        "Return JSON with keys: title (string), content (string), placeholders_used (array of strings)."
    )
    user_prompt = (
        f"Document Type: {document_type}\n"
        f"Template Style: {template_name}\n"
        f"Instructions: {instructions}\n"
        f"Provided Context: {context_details or 'None provided'}"
    )
    parsed, provider = invoke_llm_json(sys_prompt, user_prompt, settings=settings)

    if parsed and parsed.get("content"):
        return {
            "document_type": document_type,
            "template_name": template_name,
            "title": str(parsed.get("title") or f"{document_type.title()} Draft"),
            "content": str(parsed["content"]),
            "placeholders_used": [str(p) for p in (parsed.get("placeholders_used") or [])],
            "provider": provider,
        }

    # Deterministic template scaffold fallback
    key = document_type.strip().lower()
    scaffold = TEMPLATE_SCAFFOLDS.get(key, TEMPLATE_SCAFFOLDS["letter"])
    title = f"{document_type.title()} — Draft"
    body = f"{instructions.strip()}"
    if context_details.strip():
        body += f"\n\nContext:\n{context_details.strip()}"
    content = scaffold.format(title=title, body=body)
    return {
        "document_type": document_type,
        "template_name": template_name,
        "title": title,
        "content": content,
        "placeholders_used": ["[DATE]", "[ORGANIZATION NAME]", "[AUTHORIZED SIGNATORY]"],
        "provider": "deterministic-fallback",
    }


def export_generated_document(
    title: str,
    content: str,
    output_format: str,
) -> tuple[bytes, str, str]:
    paragraphs = [p.strip() for p in content.split("\n\n") if p.strip()]
    if not paragraphs:
        paragraphs = [content]
    if output_format == "pdf":
        return build_pdf_bytes(title, paragraphs), "generated_document.pdf", "application/pdf"
    return (
        build_docx_bytes(title, paragraphs),
        "generated_document.docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
