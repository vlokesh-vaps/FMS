from __future__ import annotations

from fastapi import APIRouter

from .api.ask import router as ask_router
from .api.classification import router as classification_router
from .api.comparison import router as comparison_router
from .api.extraction import router as extraction_router
from .api.generation import router as generation_router
from .api.jobs import router as jobs_router
from .api.proofreading import router as proofreading_router
from .api.redaction import router as redaction_router
from .api.summary import router as summary_router
from .api.translation import router as translation_router
from .api.tts import router as tts_router

ai_router = APIRouter()
ai_router.include_router(summary_router)
ai_router.include_router(ask_router)
ai_router.include_router(comparison_router)
ai_router.include_router(extraction_router)
ai_router.include_router(proofreading_router)
ai_router.include_router(classification_router)
ai_router.include_router(redaction_router)
ai_router.include_router(generation_router)
ai_router.include_router(tts_router)
ai_router.include_router(translation_router)
ai_router.include_router(jobs_router)
