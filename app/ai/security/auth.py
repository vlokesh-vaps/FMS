from __future__ import annotations

import hashlib
import hmac
import time
import uuid
from typing import Callable

import jwt
from fastapi import Depends, Header, HTTPException, Request

from ..config import AISettings, get_ai_settings
from ..schemas import ALL_FEATURES, TenantContext
from .rate_limit import get_rate_limiter


def _extract_bearer(authorization: str | None) -> str | None:
    if not authorization:
        return None
    parts = authorization.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise HTTPException(status_code=401, detail="Invalid Authorization header format")
    return parts[1].strip()


def _decode_fms_jwt(token: str, settings: AISettings) -> dict:
    key = settings.jwt_public_key if settings.jwt_algorithm == "RS256" else settings.jwt_secret
    if not key:
        raise HTTPException(status_code=500, detail="JWT verification key is not configured")
    try:
        payload = jwt.decode(
            token,
            key,
            algorithms=[settings.jwt_algorithm],
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            options={"require": ["exp", "iss", "aud", "mi_id"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(status_code=401, detail="Access token has expired") from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status_code=401, detail="Invalid access token") from exc
    return payload


def verify_fms_token(
    request: Request,
    authorization: str | None = Header(default=None),
    x_correlation_id: str | None = Header(default=None),
    settings: AISettings = Depends(get_ai_settings),
) -> TenantContext:
    """Validate optional VAPS FMS JWT, or fall back to standalone public context."""
    token = _extract_bearer(authorization)
    correlation_id = x_correlation_id or str(uuid.uuid4())

    if not token:
        return TenantContext(
            mi_id="public",
            user_id="anonymous",
            allowed_features=list(ALL_FEATURES),
            theme="light",
            language="en",
            correlation_id=correlation_id,
        )

    payload = _decode_fms_jwt(token, settings)
    mi_id = str(payload.get("mi_id", "")).strip()
    if not mi_id:
        raise HTTPException(status_code=401, detail="Token missing tenant identity (mi_id)")

    allowed = payload.get("allowed_features")
    if allowed is None:
        allowed = list(ALL_FEATURES)
    elif not isinstance(allowed, list):
        raise HTTPException(status_code=403, detail="Invalid allowed_features claim")

    return TenantContext(
        mi_id=mi_id,
        user_id=str(payload.get("sub") or payload.get("user_id") or "anonymous"),
        allowed_features=[str(f) for f in allowed],
        theme=str(payload.get("theme") or "light"),
        language=str(payload.get("language") or "en"),
        correlation_id=correlation_id,
    )


def require_feature(feature: str) -> Callable[[TenantContext], TenantContext]:
    """Dependency enforcing tenant feature permission and per-tenant rate limit."""

    async def _guard(tenant: TenantContext = Depends(verify_fms_token)) -> TenantContext:
        if feature not in tenant.allowed_features and "*" not in tenant.allowed_features:
            raise HTTPException(
                status_code=403,
                detail=f"Tenant '{tenant.mi_id}' is not authorized for feature '{feature}'",
            )
        limiter = get_rate_limiter()
        await limiter.check_rate_limit(tenant.mi_id)
        return tenant

    return _guard


def issue_dev_token(
    mi_id: str = "dev-tenant",
    user_id: str = "dev-user",
    allowed_features: list[str] | None = None,
    ttl_seconds: int = 900,
    settings: AISettings | None = None,
) -> str:
    """Issue a short-lived HS256 token ONLY when app_env == 'development'."""
    cfg = settings or get_ai_settings()
    if cfg.app_env != "development":
        raise HTTPException(status_code=403, detail="Dev token endpoint is disabled outside development")
    now = int(time.time())
    payload = {
        "iss": cfg.jwt_issuer,
        "aud": cfg.jwt_audience,
        "iat": now,
        "exp": now + ttl_seconds,
        "mi_id": mi_id,
        "sub": user_id,
        "allowed_features": allowed_features or list(ALL_FEATURES),
    }
    return jwt.encode(payload, cfg.jwt_secret, algorithm="HS256")


def create_download_token(job_id: str, mi_id: str, settings: AISettings) -> str:
    """Create short-lived HMAC-signed download token bound to job_id and tenant."""
    exp = int(time.time()) + settings.download_token_ttl_seconds
    msg = f"{job_id}:{mi_id}:{exp}".encode("utf-8")
    sig = hmac.new(settings.download_signing_secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return f"{exp}.{sig}"


def verify_download_token(token: str, job_id: str, mi_id: str, settings: AISettings) -> bool:
    """Verify HMAC download token expiry, signature, job_id, and tenant binding."""
    try:
        exp_str, sig = token.split(".", 1)
        exp = int(exp_str)
    except ValueError:
        return False
    if exp < int(time.time()):
        return False
    msg = f"{job_id}:{mi_id}:{exp}".encode("utf-8")
    expected = hmac.new(settings.download_signing_secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, expected)
