from __future__ import annotations

from functools import lru_cache
from typing import Any

from ..config import get_ai_settings
from ..workers.job_manager import AIJobManager


@lru_cache
def get_job_manager() -> AIJobManager:
    return AIJobManager(get_ai_settings())


def build_ai_warnings(result: dict[str, Any] | None) -> list[str]:
    """Generate clear user-facing warnings when AI fell back to deterministic mode or OCR was limited."""
    if not isinstance(result, dict):
        return []
    warnings: list[str] = []
    provider = str(result.get("provider") or "")
    if provider == "deterministic-fallback":
        warnings.append(
            "AI LLM provider is unavailable or not configured (Groq / OpenRouter); showing deterministic baseline output."
        )
    elif provider == "deterministic-regex":
        warnings.append(
            "AI contextual NER is unavailable; showing deterministic regex detection results only."
        )
    stats = result.get("document_stats")
    if isinstance(stats, dict) and stats.get("words", 1) == 0:
        warnings.append(
            "No extractable text was found in the document. If this is a scanned PDF, enable PaddleOCR."
        )
    return warnings
