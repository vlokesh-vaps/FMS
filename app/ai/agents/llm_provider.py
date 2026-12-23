from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from ..config import AISettings, get_ai_settings

logger = logging.getLogger(__name__)


def _build_primary_llm(settings: AISettings):
    if not settings.groq_api_key:
        return None
    from langchain_groq import ChatGroq

    return ChatGroq(
        api_key=settings.groq_api_key,
        model=settings.groq_model,
        temperature=0.1,
        timeout=settings.llm_timeout_seconds,
    )


def _build_fallback_llm(settings: AISettings):
    if settings.llm_fallback_provider == "none" or not settings.llm_fallback_api_key:
        return None
    from langchain_openai import ChatOpenAI

    base_url = settings.llm_fallback_base_url
    if settings.llm_fallback_provider == "openrouter" and not base_url:
        base_url = "https://openrouter.ai/api/v1"

    kwargs: dict[str, Any] = {
        "api_key": settings.llm_fallback_api_key,
        "model": settings.llm_fallback_model,
        "temperature": 0.1,
        "timeout": settings.llm_timeout_seconds,
    }
    if base_url:
        kwargs["base_url"] = base_url
    if settings.llm_fallback_provider == "openrouter" and settings.llm_fallback_reasoning:
        kwargs["extra_body"] = {"reasoning": {"enabled": True}}
    return ChatOpenAI(**kwargs)


def invoke_llm_text(
    system_prompt: str,
    user_prompt: str,
    settings: AISettings | None = None,
) -> tuple[str | None, str]:
    """Invoke Groq primary LLM, falling back to alternative provider if configured.

    Returns (response_text_or_None, provider_used).
    """
    cfg = settings or get_ai_settings()
    messages = [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]

    primary = _build_primary_llm(cfg)
    if primary is not None:
        for attempt in range(2):
            try:
                resp = primary.invoke(messages)
                return str(resp.content), f"groq:{cfg.groq_model}"
            except Exception as exc:
                if attempt == 0 and ("429" in str(exc) or "503" in str(exc)):
                    time.sleep(0.4)
                    continue
                logger.warning("Primary Groq LLM call failed (%s); attempting fallback", exc)
                break

    fallback = _build_fallback_llm(cfg)
    if fallback is not None:
        try:
            resp = fallback.invoke(messages)
            return str(resp.content), f"fallback:{cfg.llm_fallback_model}"
        except Exception as exc:
            logger.warning("Fallback LLM call failed: %s", exc)

    return None, "deterministic-fallback"


def invoke_llm_json(
    system_prompt: str,
    user_prompt: str,
    settings: AISettings | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """Invoke LLM and parse JSON object from its response."""
    raw, provider = invoke_llm_text(
        system_prompt + "\nRespond ONLY with valid JSON. Do not wrap in markdown.",
        user_prompt,
        settings=settings,
    )
    if not raw:
        return None, provider
    cleaned = raw.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
    if fence:
        cleaned = fence.group(1).strip()
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed, provider
    except json.JSONDecodeError:
        match = re.search(r"\{[\s\S]*\}", cleaned)
        if match:
            try:
                parsed = json.loads(match.group(0))
                if isinstance(parsed, dict):
                    return parsed, provider
            except json.JSONDecodeError:
                pass
    return None, provider
