from __future__ import annotations

import io
import threading
import uuid
from typing import Any

import httpx
from deep_translator import GoogleTranslator
from docx import Document as DocxDocument

from ..config import AISettings, get_ai_settings
from ...validation import sanitize_xml_text

SUPPORTED_INDIAN_LANGUAGES: dict[str, str] = {
    "hi": "Hindi",
    "ta": "Tamil",
    "te": "Telugu",
    "kn": "Kannada",
    "ml": "Malayalam",
    "bn": "Bengali",
    "mr": "Marathi",
    "gu": "Gujarati",
    "pa": "Punjabi",
    "ur": "Urdu",
    "or": "Odia",
    "as": "Assamese",
    "en": "English",
}


def _translate_google_chunked(text: str, translator: GoogleTranslator, max_chars: int = 4500) -> str:
    stripped = text.strip()
    if not stripped:
        return text
    if len(stripped) <= max_chars:
        return translator.translate(stripped) or stripped
    parts = [stripped[i : i + max_chars] for i in range(0, len(stripped), max_chars)]
    translated_parts = [translator.translate(part) or part for part in parts]
    return " ".join(translated_parts)


_AZURE_CLIENT_LOCK = threading.Lock()
_AZURE_CLIENT: httpx.Client | None = None


def _get_azure_http_client() -> httpx.Client:
    global _AZURE_CLIENT
    if _AZURE_CLIENT is None:
        with _AZURE_CLIENT_LOCK:
            if _AZURE_CLIENT is None:
                _AZURE_CLIENT = httpx.Client(
                    timeout=30.0,
                    limits=httpx.Limits(max_connections=50, max_keepalive_connections=20),
                )
    return _AZURE_CLIENT


def _translate_azure_batch(
    texts: list[str],
    source_lang: str,
    target_lang: str,
    settings: AISettings,
) -> list[str]:
    if not texts:
        return []
    endpoint = settings.azure_translator_endpoint.rstrip("/")
    url = f"{endpoint}/translate"
    params: dict[str, str] = {"api-version": "3.0", "to": target_lang}
    if source_lang and source_lang != "auto":
        params["from"] = source_lang

    headers = {
        "Ocp-Apim-Subscription-Key": settings.azure_translator_key,
        "Ocp-Apim-Subscription-Region": settings.azure_translator_region,
        "Content-type": "application/json",
        "X-ClientTraceId": str(uuid.uuid4()),
    }

    results: list[str] = []
    client = _get_azure_http_client()
    # Azure Translator accepts up to 50 elements per batch
    for i in range(0, len(texts), 50):
        batch = texts[i : i + 50]
        body = [{"text": t[:9000]} for t in batch]
        resp = client.post(url, params=params, headers=headers, json=body)
        resp.raise_for_status()
        payload = resp.json()
        for item, orig in zip(payload, batch):
            translations = item.get("translations") or []
            results.append(translations[0]["text"] if translations else orig)
    return results


def translate_docx_bytes(
    docx_bytes: bytes,
    source_lang: str = "auto",
    target_lang: str = "hi",
    provider: str = "auto",
    settings: AISettings | None = None,
) -> tuple[bytes, dict[str, Any]]:
    """Translate a DOCX document into an Indian language using Azure Translator or GoogleTranslator."""
    cfg = settings or get_ai_settings()
    target = target_lang.strip().lower()
    if target not in SUPPORTED_INDIAN_LANGUAGES:
        raise ValueError(
            f"Unsupported target language '{target_lang}'. Supported: {', '.join(SUPPORTED_INDIAN_LANGUAGES)}"
        )
    src = source_lang.strip().lower() or "auto"
    if src != "auto" and src not in SUPPORTED_INDIAN_LANGUAGES:
        raise ValueError(f"Unsupported source language '{source_lang}'")

    chosen = provider.strip().lower()
    if chosen == "auto":
        chosen = "azure" if cfg.azure_translator_key else "google"
    if chosen == "azure" and not cfg.azure_translator_key:
        raise ValueError("Azure Translator key is not configured")
    if chosen not in {"azure", "google"}:
        raise ValueError(f"Unsupported translation provider '{provider}'. Use 'auto', 'azure', or 'google'.")

    doc = DocxDocument(io.BytesIO(docx_bytes))
    para_nodes = [p for p in doc.paragraphs if p.text.strip()]
    cell_nodes = []
    tables_translated = 0
    for table in doc.tables:
        table_has_text = False
        for row in table.rows:
            for cell in row.cells:
                if cell.text.strip():
                    cell_nodes.append(cell)
                    table_has_text = True
        if table_has_text:
            tables_translated += 1

    preview: list[dict[str, str]] = []

    if chosen == "azure":
        all_texts = [p.text.strip() for p in para_nodes] + [c.text.strip() for c in cell_nodes]
        translated_all = _translate_azure_batch(all_texts, src, target, cfg)
        p_count = len(para_nodes)
        for node, orig, trans in zip(para_nodes, all_texts[:p_count], translated_all[:p_count]):
            clean_trans = sanitize_xml_text(trans)
            node.text = clean_trans
            if len(preview) < 8:
                preview.append({"original": orig[:240], "translated": clean_trans[:240]})
        for cell, trans in zip(cell_nodes, translated_all[p_count:]):
            cell.text = sanitize_xml_text(trans)
        provider_label = f"azure-translator:{cfg.azure_translator_region}"
    else:
        translator = GoogleTranslator(source=src, target=target)
        for node in para_nodes:
            orig = node.text.strip()
            clean_trans = sanitize_xml_text(_translate_google_chunked(orig, translator))
            node.text = clean_trans
            if len(preview) < 8:
                preview.append({"original": orig[:240], "translated": clean_trans[:240]})
        for cell in cell_nodes:
            cell.text = sanitize_xml_text(_translate_google_chunked(cell.text.strip(), translator))
        provider_label = "google-translator"

    out = io.BytesIO()
    doc.save(out)
    result_meta = {
        "source_language": src,
        "target_language": target,
        "target_language_name": SUPPORTED_INDIAN_LANGUAGES[target],
        "paragraphs_translated": len(para_nodes),
        "tables_translated": tables_translated,
        "preview": preview,
        "provider": provider_label,
    }
    return out.getvalue(), result_meta
