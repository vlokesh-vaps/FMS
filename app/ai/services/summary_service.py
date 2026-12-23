from __future__ import annotations

from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from ..agents.llm_provider import invoke_llm_json
from ..config import AISettings
from .document_parser import ParsedDocument, build_docx_bytes, build_pdf_bytes


class SummaryState(TypedDict, total=False):
    text: str
    filename: str
    page_count: int
    detail_level: str
    summary_data: dict[str, Any]
    provider: str


def _deterministic_summary(text: str, filename: str, page_count: int) -> dict[str, Any]:
    lines = [line.strip() for line in text.splitlines() if len(line.strip()) > 20]
    key_points = lines[:5] if lines else ["Document contains minimal extractable text."]
    word_count = len(text.split())
    return {
        "title": f"Summary of {filename}",
        "executive_summary": " ".join(key_points[:3])[:900],
        "key_points": key_points,
        "action_items": [],
        "document_stats": {
            "pages": page_count,
            "words": word_count,
            "characters": len(text),
        },
        "provider": "deterministic-fallback",
    }


def _build_summary_graph(settings: AISettings):
    def analyze_node(state: SummaryState) -> SummaryState:
        text = state["text"][:28000]
        detail = state.get("detail_level", "standard")
        sys_prompt = (
            "You are an enterprise document analyst. Summarize ONLY the provided document content. "
            "Never invent facts, names, dates, or numbers not present in the document. "
            "Return JSON with keys: title (string), executive_summary (string), "
            "key_points (array of strings), action_items (array of strings)."
        )
        user_prompt = (
            f"Filename: {state['filename']} (Pages: {state['page_count']}, Detail: {detail})\n\n"
            f"Document Text:\n{text}"
        )
        parsed, provider = invoke_llm_json(sys_prompt, user_prompt, settings=settings)
        if parsed and "executive_summary" in parsed:
            parsed["document_stats"] = {
                "pages": state["page_count"],
                "words": len(state["text"].split()),
                "characters": len(state["text"]),
            }
            parsed["provider"] = provider
            return {"summary_data": parsed, "provider": provider}
        return {
            "summary_data": _deterministic_summary(state["text"], state["filename"], state["page_count"]),
            "provider": "deterministic-fallback",
        }

    graph = StateGraph(SummaryState)
    graph.add_node("analyze", analyze_node)
    graph.add_edge(START, "analyze")
    graph.add_edge("analyze", END)
    return graph.compile()


def summarize_document(
    parsed_doc: ParsedDocument,
    detail_level: str,
    settings: AISettings,
) -> tuple[dict[str, Any], bytes, bytes]:
    """Run LangGraph summarization and return (result_dict, pdf_bytes, docx_bytes)."""
    workflow = _build_summary_graph(settings)
    out = workflow.invoke(
        {
            "text": parsed_doc.full_text,
            "filename": parsed_doc.filename,
            "page_count": len(parsed_doc.pages),
            "detail_level": detail_level,
        }
    )
    summary = out["summary_data"]
    paragraphs = [
        f"Document: {parsed_doc.filename}",
        f"Pages: {len(parsed_doc.pages)} | Words: {summary.get('document_stats', {}).get('words', 0)}",
        "",
        "Executive Summary:",
        summary.get("executive_summary", ""),
        "",
        "Key Points:",
        *[f"• {pt}" for pt in summary.get("key_points", [])],
    ]
    if summary.get("action_items"):
        paragraphs.extend(["", "Action Items:", *[f"• {a}" for a in summary["action_items"]]])

    pdf_bytes = build_pdf_bytes(summary.get("title", "Document Summary"), paragraphs)
    docx_bytes = build_docx_bytes(summary.get("title", "Document Summary"), paragraphs)
    return summary, pdf_bytes, docx_bytes
