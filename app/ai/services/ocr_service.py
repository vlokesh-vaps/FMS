from __future__ import annotations

import io
import logging
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image

logger = logging.getLogger(__name__)


def _find_tesseract() -> str | None:
    """Return path to the Tesseract binary if installed on PATH or standard Windows dirs."""
    found = shutil.which("tesseract")
    if found:
        return found
    for candidate in (
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ):
        if Path(candidate).is_file():
            return candidate
    return None


def _get_paddle_ocr() -> Any:
    """Backward-compatible helper returning the active OCR runtime handle (Tesseract)."""
    return _find_tesseract()


def extract_text_with_ocr(image_bytes: bytes, language: str = "eng") -> tuple[str, float | None]:
    """Run Tesseract OCR on image bytes and return ``(text, average_confidence)``."""
    tesseract_bin = _find_tesseract()
    if not tesseract_bin:
        return "", None

    try:
        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        try:
            import pytesseract

            pytesseract.pytesseract.tesseract_cmd = tesseract_bin
            data = pytesseract.image_to_data(
                img,
                lang=language or "eng",
                output_type=pytesseract.Output.DICT,
            )
            words: list[str] = []
            confs: list[float] = []
            for text, conf_raw in zip(data.get("text", []), data.get("conf", [])):
                token = str(text or "").strip()
                if not token:
                    continue
                words.append(token)
                try:
                    conf_val = float(conf_raw)
                    if conf_val >= 0:
                        confs.append(round(conf_val / 100.0, 3))
                except (TypeError, ValueError):
                    pass
            joined = " ".join(words).strip()
            if not joined:
                joined = pytesseract.image_to_string(img, lang=language or "eng").strip()
            avg_conf = round(sum(confs) / len(confs), 3) if confs else None
            return joined, avg_conf
        except ImportError:
            with tempfile.TemporaryDirectory(prefix="paperforge-tess-") as tmpdir:
                img_path = Path(tmpdir) / "page.png"
                img.save(img_path, format="PNG")
                proc = subprocess.run(
                    [tesseract_bin, str(img_path), "stdout", "-l", language or "eng"],
                    capture_output=True,
                    text=True,
                    timeout=60,
                    check=False,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    return proc.stdout.strip(), None
                return "", None
    except Exception as exc:
        logger.warning("Tesseract OCR failed on image: %s", exc)
        return "", None
