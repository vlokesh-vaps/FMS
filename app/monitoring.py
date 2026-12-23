"""Project-wide monitoring, rotating file logging, and password-protected encrypted log vault.

Stores all operational and audit telemetry inside ``settings.logs_dir`` (``logs/`` by default):
- ``logs/app_monitor.log``: rotating human-readable operational log.
- ``logs/events.jsonl``: rotating structured JSON-Lines monitoring log.
- ``logs/secure_vault.enc``: Fernet-encrypted audit vault keyed via PBKDF2-HMAC-SHA256 from
  ``settings.monitor_password`` so sensitive audit entries remain safe at rest.

Monitoring endpoints require password verification (constant-time comparison + brute-force
throttling) which issues a short-lived HMAC-signed monitor token.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import logging
import secrets
import threading
import time
import zipfile
from collections import Counter, deque
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from .config import Settings, get_settings

_VAULT_SALT_FILE = ".vault_salt"
_MAX_FAILED_ATTEMPTS = 5
_LOCKOUT_SECONDS = 120


def _derive_fernet_key(password: str, salt: bytes) -> bytes:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=120_000,
    )
    return base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8")))


class ProjectMonitor:
    """Thread-safe logger, metrics aggregator, and password-protected log vault."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.logs_dir: Path = Path(self.settings.logs_dir)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

        self.text_log_path = self.logs_dir / "app_monitor.log"
        self.jsonl_path = self.logs_dir / "events.jsonl"
        self.vault_path = self.logs_dir / "secure_vault.enc"
        self._salt_path = self.logs_dir / _VAULT_SALT_FILE

        self._fernet = self._init_fernet()
        self._logger = self._init_logger()
        self._failed_attempts: dict[str, deque[float]] = {}

    def _init_fernet(self) -> Fernet:
        if self._salt_path.exists():
            salt = self._salt_path.read_bytes()
        else:
            salt = secrets.token_bytes(16)
            self._salt_path.write_bytes(salt)
        key = _derive_fernet_key(self.settings.monitor_password, salt)
        return Fernet(key)

    def _init_logger(self) -> logging.Logger:
        logger = logging.getLogger("paperforge.monitor")
        logger.setLevel(logging.INFO)
        logger.propagate = False
        # Re-bind handlers if logs_dir changed (important for tests)
        for h in list(logger.handlers):
            h.close()
            logger.removeHandler(h)

        handler = RotatingFileHandler(
            self.text_log_path,
            maxBytes=self.settings.log_max_bytes,
            backupCount=self.settings.log_backup_count,
            encoding="utf-8",
        )
        handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s"))
        logger.addHandler(handler)
        return logger

    def _rotate_jsonl_if_needed(self) -> None:
        if not self.jsonl_path.exists():
            return
        if self.jsonl_path.stat().st_size < self.settings.log_max_bytes:
            return
        for idx in range(self.settings.log_backup_count, 0, -1):
            src = self.logs_dir / (f"events.jsonl.{idx}" if idx > 1 else "events.jsonl")
            dst = self.logs_dir / f"events.jsonl.{idx + 1}"
            if idx == self.settings.log_backup_count and dst.exists():
                dst.unlink(missing_ok=True)
            if src.exists():
                src.replace(dst)

    def _rotate_vault_if_needed(self) -> None:
        if not self.vault_path.exists():
            return
        if self.vault_path.stat().st_size < self.settings.log_max_bytes:
            return
        backup = self.logs_dir / "secure_vault.enc.1"
        if backup.exists():
            backup.unlink(missing_ok=True)
        self.vault_path.replace(backup)

    def record(
        self,
        category: str,
        action: str,
        status: str = "info",
        *,
        duration_ms: float | None = None,
        input_bytes: int | None = None,
        output_bytes: int | None = None,
        http_status: int | None = None,
        client_ip: str | None = None,
        correlation_id: str | None = None,
        detail: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Write a structured monitoring event to text log, JSONL, and encrypted vault."""
        entry: dict[str, Any] = {
            "id": secrets.token_hex(8),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "category": category,
            "action": action,
            "status": status,
        }
        if duration_ms is not None:
            entry["duration_ms"] = round(float(duration_ms), 2)
        if input_bytes is not None:
            entry["input_bytes"] = int(input_bytes)
        if output_bytes is not None:
            entry["output_bytes"] = int(output_bytes)
        if http_status is not None:
            entry["http_status"] = int(http_status)
        if client_ip:
            entry["client_ip"] = client_ip
        if correlation_id:
            entry["correlation_id"] = correlation_id
        if detail:
            entry["detail"] = str(detail)[:400]
        if metadata:
            entry["metadata"] = metadata

        line = json.dumps(entry, ensure_ascii=False)
        encrypted_line = self._fernet.encrypt(line.encode("utf-8")).decode("ascii")

        with self._lock:
            self._rotate_jsonl_if_needed()
            with self.jsonl_path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")

            self._rotate_vault_if_needed()
            with self.vault_path.open("a", encoding="utf-8") as vf:
                vf.write(encrypted_line + "\n")

            msg = f"[{category}] {action} status={status}"
            if duration_ms is not None:
                msg += f" duration_ms={entry['duration_ms']}"
            if http_status is not None:
                msg += f" http={http_status}"
            if detail:
                msg += f" detail={entry['detail']}"
            if status in ("failed", "error", "denied"):
                self._logger.warning(msg)
            else:
                self._logger.info(msg)

        return entry

    def verify_password(self, password: str, client_ip: str = "local") -> tuple[bool, str]:
        """Verify monitor password with constant-time check and per-IP rate limiting."""
        now = time.time()
        with self._lock:
            attempts = self._failed_attempts.setdefault(client_ip, deque())
            while attempts and now - attempts[0] > _LOCKOUT_SECONDS:
                attempts.popleft()
            if len(attempts) >= _MAX_FAILED_ATTEMPTS:
                self.record(
                    "security",
                    "monitor_unlock",
                    "denied",
                    client_ip=client_ip,
                    detail="Too many failed password attempts; temporarily locked",
                )
                return False, "Too many failed attempts. Please wait 2 minutes before retrying."

        expected = self.settings.monitor_password.encode("utf-8")
        supplied = (password or "").encode("utf-8")
        ok = bool(password) and hmac.compare_digest(supplied, expected)

        if not ok:
            with self._lock:
                self._failed_attempts.setdefault(client_ip, deque()).append(now)
            self.record("security", "monitor_unlock", "denied", client_ip=client_ip, detail="Invalid monitor password")
            return False, "Invalid monitoring password."

        with self._lock:
            self._failed_attempts.pop(client_ip, None)
        self.record("security", "monitor_unlock", "completed", client_ip=client_ip, detail="Monitor unlocked")
        return True, "Unlocked"

    def issue_token(self) -> tuple[str, int]:
        """Issue a short-lived HMAC-signed monitoring access token."""
        exp = int(time.time()) + int(self.settings.monitor_token_ttl_seconds)
        nonce = secrets.token_hex(8)
        msg = f"{exp}.{nonce}".encode("utf-8")
        sig = hmac.new(self.settings.monitor_signing_secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
        return f"{exp}.{nonce}.{sig}", exp

    def verify_token(self, token: str | None) -> bool:
        """Validate a monitor access token."""
        if not token:
            return False
        parts = token.split(".", 2)
        if len(parts) != 3:
            return False
        exp_str, nonce, sig = parts
        try:
            exp = int(exp_str)
        except ValueError:
            return False
        if exp < int(time.time()):
            return False
        msg = f"{exp_str}.{nonce}".encode("utf-8")
        expected = hmac.new(self.settings.monitor_signing_secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
        return hmac.compare_digest(sig, expected)

    def read_events(
        self,
        *,
        category: str | None = None,
        status: str | None = None,
        search: str | None = None,
        limit: int = 200,
        prefer_vault: bool = True,
    ) -> list[dict[str, Any]]:
        """Read and filter recent monitoring events (decrypting from vault when available)."""
        events: list[dict[str, Any]] = []
        with self._lock:
            if prefer_vault and self.vault_path.exists():
                lines = self.vault_path.read_text(encoding="utf-8", errors="ignore").splitlines()
                for line in reversed(lines):
                    if not line.strip():
                        continue
                    try:
                        raw = self._fernet.decrypt(line.strip().encode("ascii")).decode("utf-8")
                        events.append(json.loads(raw))
                    except (InvalidToken, json.JSONDecodeError):
                        continue
            elif self.jsonl_path.exists():
                lines = self.jsonl_path.read_text(encoding="utf-8", errors="ignore").splitlines()
                for line in reversed(lines):
                    if not line.strip():
                        continue
                    try:
                        events.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue

        q = (search or "").strip().lower()
        filtered: list[dict[str, Any]] = []
        for ev in events:
            if category and category != "all" and ev.get("category") != category:
                continue
            if status and status != "all" and ev.get("status") != status:
                continue
            if q and q not in json.dumps(ev, ensure_ascii=False).lower():
                continue
            filtered.append(ev)
            if len(filtered) >= max(1, min(limit, 1000)):
                break
        return filtered

    def summary(self) -> dict[str, Any]:
        """Compute live monitoring metrics and logs folder storage details."""
        events = self.read_events(limit=1000)
        cat_counts = Counter(e.get("category", "unknown") for e in events)
        status_counts = Counter(e.get("status", "unknown") for e in events)
        action_counts = Counter(e.get("action", "unknown") for e in events)
        durations = [float(e["duration_ms"]) for e in events if isinstance(e.get("duration_ms"), (int, float))]

        log_files = []
        total_log_bytes = 0
        for p in sorted(self.logs_dir.iterdir()):
            if p.is_file() and p.name != _VAULT_SALT_FILE:
                sz = p.stat().st_size
                total_log_bytes += sz
                log_files.append({"name": p.name, "size_bytes": sz})

        total = len(events)
        failed = status_counts.get("failed", 0) + status_counts.get("error", 0)
        return {
            "total_events": total,
            "failed_events": failed,
            "denied_events": status_counts.get("denied", 0),
            "success_rate": round(((total - failed) / total) * 100, 1) if total else 100.0,
            "avg_duration_ms": round(sum(durations) / len(durations), 1) if durations else 0.0,
            "by_category": dict(cat_counts),
            "by_status": dict(status_counts),
            "top_actions": [{"action": a, "count": c} for a, c in action_counts.most_common(10)],
            "logs_dir": str(self.logs_dir.resolve()),
            "total_log_bytes": total_log_bytes,
            "log_files": log_files,
            "vault_encrypted": self.vault_path.exists(),
        }

    def export_bundle(self, password_protected_only: bool = False) -> bytes:
        """Package the logs folder into a downloadable ZIP archive."""
        buf = io.BytesIO()
        with self._lock, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for p in sorted(self.logs_dir.iterdir()):
                if not p.is_file() or p.name == _VAULT_SALT_FILE:
                    continue
                if password_protected_only and not p.name.startswith("secure_vault"):
                    continue
                zf.write(p, arcname=f"logs/{p.name}")
        buf.seek(0)
        return buf.getvalue()


_MONITOR: ProjectMonitor | None = None
_MONITOR_LOCK = threading.Lock()


def get_monitor(settings: Settings | None = None) -> ProjectMonitor:
    global _MONITOR
    if _MONITOR is None or settings is not None:
        with _MONITOR_LOCK:
            if _MONITOR is None or settings is not None:
                _MONITOR = ProjectMonitor(settings=settings)
    return _MONITOR
