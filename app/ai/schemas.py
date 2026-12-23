from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

FeatureName = Literal[
    "summary",
    "ask",
    "comparison",
    "extraction",
    "proofreading",
    "classification",
    "redaction",
    "generation",
    "tts",
    "translation",
]

ALL_FEATURES: list[FeatureName] = [
    "summary",
    "ask",
    "comparison",
    "extraction",
    "proofreading",
    "classification",
    "redaction",
    "generation",
    "tts",
    "translation",
]


class TenantContext(BaseModel):
    mi_id: str
    user_id: str
    allowed_features: list[str] = Field(default_factory=lambda: list(ALL_FEATURES))
    theme: str = "light"
    language: str = "en"
    correlation_id: str = ""


class AIJobResponse(BaseModel):
    job_id: str
    feature: str
    status: Literal["queued", "processing", "completed", "failed", "cancelled"]
    progress: int = 0
    sync: bool = False
    result: dict[str, Any] | None = None
    download_url: str | None = None
    download_filename: str | None = None
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None
    correlation_id: str = ""


class AskTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class AskQueryRequest(BaseModel):
    job_id: str
    question: str = Field(min_length=1, max_length=4000)
    history: list[AskTurn] = Field(default_factory=list, max_length=20)


class RedactionEntityInput(BaseModel):
    id: str
    category: str
    text: str
    page: int | None = None
    redact: bool = True


class RedactionApplyRequest(BaseModel):
    job_id: str
    entities: list[RedactionEntityInput] = Field(default_factory=list)
    custom_terms: list[str] = Field(default_factory=list)


class ProofreadExportItem(BaseModel):
    original: str
    corrected: str
    accepted: bool = True


class ProofreadExportRequest(BaseModel):
    original_text: str
    suggestions: list[ProofreadExportItem] = Field(default_factory=list)
    output_format: Literal["docx", "pdf"] = "docx"
    title: str = "Proofread Document"


class GenerationCreateRequest(BaseModel):
    document_type: str = Field(min_length=2, max_length=80)
    instructions: str = Field(min_length=5, max_length=4000)
    template_name: str = "standard"
    tone: str = "formal"
    context_details: str = ""


class GenerationExportRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=50000)
    output_format: Literal["docx", "pdf"] = "docx"
