"""Modular worker queue orchestrator with separate per-engine concurrency limits & timeouts."""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import urljoin, urlparse

from .config import Settings, get_settings
from .validation import verify_output_integrity

TOOL_QUEUE_MAP: dict[str, str] = {
    "word-to-pdf": "office",
    "excel-to-pdf": "office",
    "powerpoint-to-pdf": "office",
    "ocr": "ocr",
    "html-to-pdf": "html",
}


@dataclass(frozen=True)
class QueueStatus:
    name: str
    concurrency_limit: int
    active: int


class ConversionOrchestrator:
    """Routes conversion tasks across isolated resource queues (`pdf`, `office`, `ocr`, `html`)."""

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self._semaphores: dict[str, asyncio.Semaphore] = {
            "pdf": asyncio.Semaphore(max(1, self.settings.pdf_worker_concurrency)),
            "office": asyncio.Semaphore(max(1, self.settings.office_worker_concurrency)),
            "ocr": asyncio.Semaphore(max(1, self.settings.ocr_worker_concurrency)),
            "html": asyncio.Semaphore(max(1, self.settings.html_worker_concurrency)),
        }
        self._limits: dict[str, int] = {
            "pdf": max(1, self.settings.pdf_worker_concurrency),
            "office": max(1, self.settings.office_worker_concurrency),
            "ocr": max(1, self.settings.ocr_worker_concurrency),
            "html": max(1, self.settings.html_worker_concurrency),
        }
        self._active: dict[str, int] = {k: 0 for k in self._semaphores}

    def queue_for_tool(self, tool: str, options: dict[str, Any] | None = None) -> str:
        opts = options or {}
        if tool in {"pdf-to-word", "pdf-to-excel", "pdf-to-powerpoint"} and opts.get("use_ocr"):
            return "ocr"
        if tool == "images-to-pdf" and opts.get("ocr_searchable"):
            return "ocr"
        return TOOL_QUEUE_MAP.get(tool, "pdf")

    def status_snapshot(self) -> list[QueueStatus]:
        return [
            QueueStatus(name=k, concurrency_limit=self._limits[k], active=self._active[k])
            for k in ("pdf", "office", "ocr", "html")
        ]

    async def execute(
        self,
        tool: str,
        operation: Callable[[Any], Any],
        payload: Any = None,
        options: dict[str, Any] | None = None,
        timeout_seconds: int | None = None,
    ) -> Any:
        q_name = self.queue_for_tool(tool, options)
        sem = self._semaphores[q_name]
        timeout = timeout_seconds or self.settings.task_timeout_seconds

        async with sem:
            self._active[q_name] += 1
            try:
                result = await asyncio.wait_for(asyncio.to_thread(operation, payload), timeout=timeout)
                items = result if isinstance(result, list) else [result]
                for item in items:
                    verify_output_integrity(item.content, item.filename, item.media_type)
                return result
            except asyncio.TimeoutError as exc:
                raise TimeoutError(f"Conversion timed out after {timeout}s in {q_name} worker") from exc
            finally:
                self._active[q_name] = max(0, self._active[q_name] - 1)


_ORCHESTRATOR: ConversionOrchestrator | None = None


def get_orchestrator(settings: Settings | None = None) -> ConversionOrchestrator:
    global _ORCHESTRATOR
    if _ORCHESTRATOR is None:
        _ORCHESTRATOR = ConversionOrchestrator(settings)
    return _ORCHESTRATOR


def validate_public_url(url: str) -> str:
    """Validate URL scheme and verify all resolved IPs are public (SSRF protection)."""
    parsed = urlparse((url or "").strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Provide a valid http:// or https:// URL")
    host = (parsed.hostname or "").strip().lower()
    if not host or host in {"localhost", "127.0.0.1", "::1", "metadata.google.internal"}:
        raise ValueError("Private or localhost URLs are not permitted")
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError as exc:
        raise ValueError(f"Could not resolve hostname: {host}") from exc
    if not infos:
        raise ValueError(f"Could not resolve hostname: {host}")
    for info in infos:
        ip_str = info[4][0]
        try:
            ip_obj = ipaddress.ip_address(ip_str)
            if (
                ip_obj.is_private
                or ip_obj.is_loopback
                or ip_obj.is_link_local
                or ip_obj.is_reserved
                or ip_obj.is_multicast
                or ip_obj.is_unspecified
            ):
                raise ValueError("Private or internal network URLs are not permitted")
        except ValueError as exc:
            if "not permitted" in str(exc):
                raise
    return url.strip()


def fetch_public_url_safely(url: str, timeout: float = 15.0, max_bytes: int = 10 * 1024 * 1024) -> str:
    """Fetch public HTML over HTTP(S) validating every redirect hop against SSRF."""
    import httpx

    current = validate_public_url(url)
    with httpx.Client(timeout=timeout, follow_redirects=False) as client:
        for _ in range(5):
            validate_public_url(current)
            resp = client.get(current, headers={"User-Agent": "PaperforgeHTMLRenderer/1.0"})
            if resp.status_code in {301, 302, 303, 307, 308}:
                loc = resp.headers.get("location")
                if not loc:
                    break
                current = validate_public_url(urljoin(current, loc))
                continue
            resp.raise_for_status()
            if len(resp.content) > max_bytes:
                raise ValueError("Remote webpage exceeds maximum HTML size limit")
            return resp.text
    raise ValueError("Too many redirects while fetching URL")
