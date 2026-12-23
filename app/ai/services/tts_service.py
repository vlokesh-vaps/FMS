from __future__ import annotations

import io
from typing import Any

from gtts import gTTS

SUPPORTED_TTS_LANGUAGES: dict[str, str] = {
    "en": "English",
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
}

MAX_TTS_CHARS = 15000


def synthesize_speech(
    text: str,
    language: str = "en",
    slow: bool = False,
) -> tuple[bytes, dict[str, Any]]:
    """Convert text to MP3 audio using Google open-source gTTS."""
    cleaned = " ".join(text.split())
    if not cleaned:
        raise ValueError("No readable text provided for Text-to-Speech")

    lang = language.strip().lower()
    if lang not in SUPPORTED_TTS_LANGUAGES:
        raise ValueError(
            f"Unsupported TTS language '{language}'. Supported: {', '.join(SUPPORTED_TTS_LANGUAGES)}"
        )

    truncated = len(cleaned) > MAX_TTS_CHARS
    payload_text = cleaned[:MAX_TTS_CHARS]

    buf = io.BytesIO()
    tts = gTTS(text=payload_text, lang=lang, slow=slow)
    tts.write_to_fp(buf)
    audio_bytes = buf.getvalue()

    meta = {
        "language": lang,
        "language_name": SUPPORTED_TTS_LANGUAGES[lang],
        "slow": slow,
        "character_count": len(payload_text),
        "word_count": len(payload_text.split()),
        "truncated": truncated,
        "audio_bytes": len(audio_bytes),
        "provider": "gtts",
    }
    return audio_bytes, meta
