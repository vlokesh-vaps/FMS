from __future__ import annotations

import difflib
from typing import Any

from ..agents.llm_provider import invoke_llm_json
from ..config import AISettings
from .document_parser import ParsedDocument, build_docx_bytes, build_pdf_bytes


def compare_documents(
    doc_a: ParsedDocument,
    doc_b: ParsedDocument,
    settings: AISettings,
) -> tuple[dict[str, Any], bytes, bytes]:
    """Deterministic paragraph + table comparison with optional semantic LLM summary."""
    paras_a = doc_a.all_paragraphs
    paras_b = doc_b.all_paragraphs

    matcher = difflib.SequenceMatcher(None, paras_a, paras_b, autojunk=False)
    similarity_pct = round(matcher.ratio() * 100, 2)

    changes: list[dict[str, Any]] = []
    added_count = deleted_count = modified_count = unchanged_count = 0

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            unchanged_count += i2 - i1
        elif tag == "insert":
            for p in paras_b[j1:j2]:
                added_count += 1
                changes.append({"type": "added", "before": None, "after": p})
        elif tag == "delete":
            for p in paras_a[i1:i2]:
                deleted_count += 1
                changes.append({"type": "deleted", "before": p, "after": None})
        elif tag == "replace":
            a_slice = paras_a[i1:i2]
            b_slice = paras_b[j1:j2]
            pair_len = max(len(a_slice), len(b_slice))
            for k in range(pair_len):
                before = a_slice[k] if k < len(a_slice) else None
                after = b_slice[k] if k < len(b_slice) else None
                if before is not None and after is not None:
                    modified_count += 1
                    changes.append({"type": "modified", "before": before, "after": after})
                elif after is not None:
                    added_count += 1
                    changes.append({"type": "added", "before": None, "after": after})
                elif before is not None:
                    deleted_count += 1
                    changes.append({"type": "deleted", "before": before, "after": None})

    # Table comparison
    tables_a = [" | ".join(" ; ".join(r) for r in tbl) for tbl in doc_a.all_tables]
    tables_b = [" | ".join(" ; ".join(r) for r in tbl) for tbl in doc_b.all_tables]
    table_diff_count = 0
    if tables_a != tables_b:
        t_matcher = difflib.SequenceMatcher(None, tables_a, tables_b)
        for tag, i1, i2, j1, j2 in t_matcher.get_opcodes():
            if tag != "equal":
                table_diff_count += max(i2 - i1, j2 - j1)

    semantic_summary = "No major semantic differences detected." if not changes else (
        f"Detected {added_count} additions, {deleted_count} deletions, and {modified_count} modifications."
    )
    provider = "deterministic"

    if changes:
        diff_preview = "\n".join(
            f"[{c['type'].upper()}] BEFORE: {c['before'] or '-'} | AFTER: {c['after'] or '-'}"
            for c in changes[:25]
        )
        parsed, llm_provider = invoke_llm_json(
            "You are a document comparison analyst. Summarize the key factual & semantic differences "
            "between Document A and Document B based ONLY on the provided diff. "
            "Return JSON with keys: semantic_summary (string), key_impacts (array of strings).",
            f"Doc A: {doc_a.filename}\nDoc B: {doc_b.filename}\nSimilarity: {similarity_pct}%\n\n{diff_preview}",
            settings=settings,
        )
        if parsed and "semantic_summary" in parsed:
            semantic_summary = parsed["semantic_summary"]
            key_impacts = parsed.get("key_impacts", [])
            provider = llm_provider
        else:
            key_impacts = []
    else:
        key_impacts = []

    result = {
        "document_a": doc_a.filename,
        "document_b": doc_b.filename,
        "similarity_percentage": similarity_pct,
        "stats": {
            "added": added_count,
            "deleted": deleted_count,
            "modified": modified_count,
            "unchanged": unchanged_count,
            "table_differences": table_diff_count,
        },
        "semantic_summary": semantic_summary,
        "key_impacts": key_impacts,
        "changes": changes[:200],
        "provider": provider,
    }

    report_lines = [
        f"Document A: {doc_a.filename}",
        f"Document B: {doc_b.filename}",
        f"Similarity: {similarity_pct}%",
        f"Added: {added_count} | Deleted: {deleted_count} | Modified: {modified_count} | Table Diffs: {table_diff_count}",
        "",
        "Semantic Summary:",
        semantic_summary,
        "",
        "Detailed Differences:",
    ]
    for c in changes[:80]:
        report_lines.append(f"[{c['type'].upper()}]")
        if c["before"]:
            report_lines.append(f"  - Before: {c['before']}")
        if c["after"]:
            report_lines.append(f"  + After:  {c['after']}")

    pdf_bytes = build_pdf_bytes("Document Comparison Report", report_lines)
    docx_bytes = build_docx_bytes("Document Comparison Report", report_lines)
    return result, pdf_bytes, docx_bytes
