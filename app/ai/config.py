from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class AISettings(BaseSettings):
    """Configuration for the stateless AI Document Intelligence subsystem."""

    app_env: Literal["development", "staging", "production"] = "development"
    log_level: str = "INFO"

    # Temporary stateless workspace settings
    temp_dir: Path = Path("data/ai_temp_jobs")
    temp_retention_seconds: int = 900  # 15 minutes
    max_upload_bytes: int = 25 * 1024 * 1024  # 25 MB hard cap
    sync_size_threshold_bytes: int = 5 * 1024 * 1024  # 5 MB fast synchronous path
    max_pdf_pages: int = 150

    # Primary & fallback LLM providers
    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"
    llm_fallback_provider: str = "openrouter"  # openrouter | openai | compatible | none
    llm_fallback_api_key: str = ""
    llm_fallback_base_url: str = "https://openrouter.ai/api/v1"
    llm_fallback_model: str = "nvidia/nemotron-3.5-lightning:free"
    llm_fallback_reasoning: bool = True
    llm_timeout_seconds: int = 60

    # Tenant & JWT security (VAPS FMS)
    jwt_algorithm: Literal["HS256", "RS256"] = "HS256"
    jwt_issuer: str = "vaps-fms"
    jwt_audience: str = "ai-document-intelligence"
    jwt_secret: str = "dev-insecure-change-in-production-secret-key-32bytes"
    jwt_public_key: str = ""
    download_signing_secret: str = "dev-download-signing-secret-change-in-prod"
    download_token_ttl_seconds: int = 300

    # Iframe & CORS
    allowed_iframe_origins: str = "http://localhost:8010,https://fms.vapstech.com,https://fmsstagging.vapstech.com:5008,https://*.vapstech.com"
    cors_origins: str = "http://localhost:8010,https://fmsstagging.vapstech.com:5008"

    # Optional Redis for async job state (TTL-only, no persistence)
    redis_url: str = ""
    redis_job_ttl_seconds: int = 1800

    # Multi-ERP concurrency & rate-limiting (~10 ERPs)
    tenant_rpm: int = 60
    tenant_max_concurrent: int = 5
    global_heavy_concurrency: int = 8
    temp_sweep_interval_seconds: int = 60

    # Azure AI Translator (optional; used alongside Google open-source translator)
    azure_translator_key: str = ""
    azure_translator_endpoint: str = "https://api.cognitive.microsofttranslator.com"
    azure_translator_region: str = "centralindia"

    model_config = SettingsConfigDict(env_file=".env", env_prefix="AI_DOC_", extra="ignore")

    @property
    def iframe_ancestors_header(self) -> str:
        origins = [o.strip() for o in self.allowed_iframe_origins.split(",") if o.strip()]
        return "frame-ancestors 'self' " + " ".join(origins)

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_ai_settings() -> AISettings:
    settings = AISettings()
    settings.temp_dir.mkdir(parents=True, exist_ok=True)
    return settings
