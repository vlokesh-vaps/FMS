from __future__ import annotations

import json
import re
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from ..agents.llm_provider import invoke_llm_json
from ..config import AISettings
from ..schemas import AskTurn
from .document_parser import ParsedDocument


class AskState(TypedDict, total=False):
    question: str
    chunks: list[dict[str, Any]]
    history: list[dict[str, str]]
    relevant_chunks: list[dict[str, Any]]
    answer_data: dict[str, Any]


def build_document_chunks(docs: list[ParsedDocument], chunk_size: int = 1200) -> list[dict[str, Any]]:
    """Split parsed documents into page-attributed chunks for stateless retrieval."""
    chunks: list[dict[str, Any]] = []
    for doc in docs:
        for page in doc.pages:
            text = page.text.strip()
            if not text:
                continue
            for i in range(0, len(text), chunk_size):
                segment = text[i : i + chunk_size].strip()
                if segment:
                    chunks.append(
                        {
                            "filename": doc.filename,
                            "page": page.page_number,
                            "text": segment,
                        }
                    )
    return chunks


def _score_chunks(question: str, chunks: list[dict[str, Any]], top_k: int = 5) -> list[dict[str, Any]]:
    terms = set(re.findall(r"[a-zA-Z0-9]{3,}", question.lower()))
    if not terms:
        return chunks[:top_k]
    scored: list[tuple[int, int, dict[str, Any]]] = []
    for idx, ch in enumerate(chunks):
        lower = ch["text"].lower()
        hits = sum(lower.count(t) for t in terms)
        scored.append((hits, -idx, ch))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    selected = [item[2] for item in scored[:top_k] if item[0] > 0]
    return selected if selected else chunks[:top_k]


def _build_ask_graph(settings: AISettings):
    def retrieve_node(state: AskState) -> AskState:
        return {"relevant_chunks": _score_chunks(state["question"], state["chunks"], top_k=5)}

    def answer_node(state: AskState) -> AskState:
        relevant = state.get("relevant_chunks", [])
        if not relevant:
            return {
                "answer_data": {
                    "answer": "No readable text was found in the uploaded document(s).",
                    "citations": [],
                    "provider": "deterministic-fallback",
                }
            }
        context_block = "\n\n".join(
            f"[Source: {c['filename']} | Page {c['page']}]\n{c['text']}" for c in relevant
        )
        history_block = "\n".join(
            f"{t['role'].upper()}: {t['content']}" for t in state.get("history", [])[-6:]
        )
        sys_prompt = (
            "You are a stateless document Q&A assistant. Answer the user's question using ONLY "
            "the provided document excerpts. If the answer is not in the excerpts, state that clearly. "
            "Return JSON with keys: answer (string), citations (array of {filename, page, quote})."
        )
        user_prompt = (
            f"Recent Conversation (in-memory only):\n{history_block or 'None'}\n\n"
            f"Document Excerpts:\n{context_block}\n\n"
            f"Question: {state['question']}"
        )
        parsed, provider = invoke_llm_json(sys_prompt, user_prompt, settings=settings)
        if parsed and "answer" in parsed:
            parsed["provider"] = provider
            return {"answer_data": parsed}

        # Deterministic grounded excerpt fallback
        top = relevant[0]
        snippet = top["text"][:450].strip()
        return {
            "answer_data": {
                "answer": f"Based on {top['filename']} (Page {top['page']}): {snippet}",
                "citations": [{"filename": top["filename"], "page": top["page"], "quote": snippet[:180]}],
                "provider": "deterministic-fallback",
            }
        }

    graph = StateGraph(AskState)
    graph.add_node("retrieve", retrieve_node)
    graph.add_node("answer", answer_node)
    graph.add_edge(START, "retrieve")
    graph.add_edge("retrieve", "answer")
    graph.add_edge("answer", END)
    return graph.compile()


def answer_document_question(
    chunks: list[dict[str, Any]],
    question: str,
    history: list[AskTurn],
    settings: AISettings,
) -> dict[str, Any]:
    workflow = _build_ask_graph(settings)
    out = workflow.invoke(
        {
            "question": question,
            "chunks": chunks,
            "history": [{"role": h.role, "content": h.content} for h in history],
        }
    )
    return out["answer_data"]


def serialize_chunks(chunks: list[dict[str, Any]]) -> bytes:
    return json.dumps(chunks, ensure_ascii=False).encode("utf-8")


def deserialize_chunks(raw: bytes) -> list[dict[str, Any]]:
    return json.loads(raw.decode("utf-8"))
