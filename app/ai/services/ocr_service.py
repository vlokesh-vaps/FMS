from __future__ import annotations

import io
import logging
import threading
from typing import Any

from PIL import Image

logger = logging.getLogger(__name__)

_OCR_LOCK = threading.Lock()
_OCR_INSTANCE: Any = None
_OCR_UNAVAILABLE = False


def _get_paddle_ocr():
    global _OCR_INSTANCE, _OCR_UNAVAILABLE
    if _OCR_UNAVAILABLE:
        return None
    if _OCR_INSTANCE is not None:
        return _OCR_INSTANCE
    with _OCR_LOCK:
        if _OCR_INSTANCE is not None:
            return _OCR_INSTANCE
        try:
            from paddleocr import PaddleOCR

            _OCR_INSTANCE = PaddleOCR(use_angle_cls=True, lang="en", show_log=False)
            return _OCR_INSTANCE
        except Exception as exc:
            logger.info("PaddleOCR unavailable in current runtime (%s); falling back to no-op OCR", exc)
            _OCR_UNAVAILABLE = True
            return None


def extract_text_with_ocr(image_bytes: bytes) -> tuple[str, float | None]:
    """Run PaddleOCR on image bytes and return (text, average_confidence)."""
    ocr = _get_paddle_ocr()
    if ocr is None:
        return "", None

    try:
        import numpy as np

        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        arr = np.array(img)
        result = ocr.ocr(arr, cls=True)
        if not result:
            return "", None
        lines: list[str] = []
        confs: list[float] = []
        for block in result:
            if not block:
                continue
            for item in block:
                if len(item) >= 2 and isinstance(item[1], (list, tuple)) and len(item[1]) >= 2:
                    txt, conf = str(item[1][0]), float(item[1][1])
                    if txt.strip():
                        lines.append(txt.strip())
                        confs.append(conf)
        avg_conf = round(sum(confs) / len(confs), 3) if confs else None
        return "\n".join(lines), avg_conf
    except Exception as exc:
        logger.warning("OCR failed on image: %s", exc)
        return "", None
