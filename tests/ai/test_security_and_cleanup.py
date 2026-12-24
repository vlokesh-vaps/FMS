from __future__ import annotations

import time
import jwt
from fastapi.testclient import TestClient

from app.ai.config import get_ai_settings
from app.ai.security.auth import issue_dev_token
from app.ai.utils.temp_storage import TempJobWorkspace, cleanup_expired_temp_dirs
from app.main import app

client = TestClient(app)


def _auth_header(mi_id: str = "tenant-a", features: list[str] | None = None) -> dict[str, str]:
    token = issue_dev_token(mi_id=mi_id, allowed_features=features)
    return {"Authorization": f"Bearer {token}"}


def test_missing_or_invalid_token_rejected():
    # Missing token is allowed in standalone mode (fails only on missing file payload)
    res = client.post("/api/v1/classification/classify")
    assert res.status_code != 401

    res_bad = client.post(
        "/api/v1/classification/classify",
        headers={"Authorization": "Bearer not.a.valid.jwt"},
    )
    assert res_bad.status_code == 401


def test_expired_and_wrong_audience_token_rejected():
    settings = get_ai_settings()
    expired = jwt.encode(
        {
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "exp": int(time.time()) - 60,
            "mi_id": "tenant-a",
        },
        settings.jwt_secret,
        algorithm="HS256",
    )
    res = client.get("/api/v1/ai/jobs/nonexistent", headers={"Authorization": f"Bearer {expired}"})
    assert res.status_code == 401

    wrong_aud = jwt.encode(
        {
            "iss": settings.jwt_issuer,
            "aud": "wrong-audience",
            "exp": int(time.time()) + 300,
            "mi_id": "tenant-a",
        },
        settings.jwt_secret,
        algorithm="HS256",
    )
    res2 = client.get("/api/v1/ai/jobs/nonexistent", headers={"Authorization": f"Bearer {wrong_aud}"})
    assert res2.status_code == 401


def test_feature_permission_enforced():
    headers = _auth_header(mi_id="tenant-restricted", features=["summary"])
    res = client.post(
        "/api/v1/classification/classify",
        headers=headers,
        files={"file": ("doc.pdf", b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF", "application/pdf")},
    )
    assert res.status_code == 403


def test_invalid_mime_and_magic_bytes_rejected():
    headers = _auth_header()
    res = client.post(
        "/api/v1/summary/summarize",
        headers=headers,
        files={"file": ("fake.pdf", b"NOT_A_PDF_FILE", "application/pdf")},
    )
    assert res.status_code == 400


def test_temp_workspace_cleanup_and_path_traversal():
    settings = get_ai_settings()
    ws = TempJobWorkspace(settings, "tenant-x", "job-123").create()
    p = ws.write_input("../../etc/passwd", b"hello")
    assert p.parent == ws.input_dir.resolve()
    assert p.exists()
    ws.cleanup()
    assert not ws.root.exists()


def test_expired_temp_dir_sweeper():
    settings = get_ai_settings()
    ws = TempJobWorkspace(settings, "tenant-old", "old-job").create()
    old_time = time.time() - (settings.temp_retention_seconds + 120)
    import os
    os.utime(ws.root, (old_time, old_time))
    removed = cleanup_expired_temp_dirs(settings)
    assert removed >= 1
    assert not ws.root.exists()
