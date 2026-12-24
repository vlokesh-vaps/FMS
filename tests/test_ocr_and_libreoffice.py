from __future__ import annotations

import builtins
import io
import time
from pathlib import Path
from types import SimpleNamespace

import pymupdf as fitz
import pytest
from fastapi.testclient import TestClient

from app import advanced_ops
from app.config import get_settings
from app.main import app
from app.pdf_ops import PdfOperationError, PdfResult


def _make_sample_pdf(text: str = "Hello OCR") -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    if text:
        page.insert_text((72, 72), text)
    buf = io.BytesIO()
    doc.save(buf)
    doc.close()
    return buf.getvalue()


def test_capabilities_endpoint_returns_expected_keys():
    client = TestClient(app)
    resp = client.get("/api/v1/capabilities")
    assert resp.status_code == 200
    payload = resp.json()
    for key in ("libreoffice", "libreoffice_path", "tesseract", "ocrmypdf", "pytesseract"):
        assert key in payload


def test_find_libreoffice_uses_configured_path(tmp_path, monkeypatch):
    fake_soffice = tmp_path / "soffice.exe"
    fake_soffice.write_bytes(b"")
    settings = get_settings()
    monkeypatch.setattr(settings, "libreoffice_path", str(fake_soffice))
    assert advanced_ops._find_libreoffice() == str(fake_soffice)


def test_office_to_pdf_uses_libreoffice_isolated_profile(monkeypatch):
    captured_cmds: list[list[str]] = []
    valid_pdf = _make_sample_pdf("Converted via LibreOffice")

    def fake_run(cmd, *args, **kwargs):
        captured_cmds.append(list(cmd))
        out_dir = Path(cmd[cmd.index("--outdir") + 1])
        input_path = Path(cmd[-1])
        out_pdf = out_dir / f"{input_path.stem}.pdf"
        out_pdf.write_bytes(valid_pdf)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(advanced_ops, "_find_libreoffice", lambda: "/usr/bin/soffice")
    monkeypatch.setattr(advanced_ops.subprocess, "run", fake_run)

    result = advanced_ops.office_to_pdf(b"dummy-doc-bytes", ".odt")
    assert result.content == valid_pdf
    assert result.filename == "converted.pdf"
    assert result.metadata["engine"] == "libreoffice"
    assert result.metadata["format"] == ".odt"
    assert len(captured_cmds) == 1
    cmd = captured_cmds[0]
    assert cmd[0] == "/usr/bin/soffice"
    assert any(arg.startswith("-env:UserInstallation=") for arg in cmd)
    assert "--norestore" in cmd
    assert "--invisible" in cmd
    assert "--nolockcheck" in cmd


def test_ocr_pdf_ocrmypdf_engine_errors_when_tesseract_missing(monkeypatch):
    sample = _make_sample_pdf("")
    monkeypatch.setattr(advanced_ops.shutil, "which", lambda _name: None)
    monkeypatch.setattr("app.ai.services.ocr_service._find_tesseract", lambda: None)
    with pytest.raises(PdfOperationError, match="Tesseract|OCRmyPDF"):
        advanced_ops.ocr_pdf(sample, language="eng", engine="ocrmypdf")


def test_ocr_pdf_ocrmypdf_mocked_success(monkeypatch):
    sample = _make_sample_pdf("")
    ocr_output = _make_sample_pdf("Recognized text")

    def fake_which(name: str):
        return "/usr/bin/tesseract" if name == "tesseract" else None

    def fake_run(cmd, *args, **kwargs):
        out_pdf = Path(cmd[-1])
        out_pdf.write_bytes(ocr_output)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    fake_ocrmypdf = SimpleNamespace()
    orig_import = builtins.__import__

    def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "ocrmypdf":
            return fake_ocrmypdf
        return orig_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(advanced_ops.shutil, "which", fake_which)
    monkeypatch.setattr("app.ai.services.ocr_service._find_tesseract", lambda: "/usr/bin/tesseract")
    monkeypatch.setattr(advanced_ops.subprocess, "run", fake_run)
    monkeypatch.setattr(builtins, "__import__", fake_import)

    res = advanced_ops.ocr_pdf(sample, language="deu", engine="ocrmypdf")
    assert res.content == ocr_output
    assert res.filename == "searchable.pdf"
    assert res.metadata["engine"] == "ocrmypdf"
    assert res.metadata["language"] == "deu"


def test_ocr_job_endpoint_forwards_engine_and_language(monkeypatch):
    sample = _make_sample_pdf("Scan page")
    calls: list[tuple[str, str]] = []

    def fake_ocr(data: bytes, language: str = "eng", engine: str = "auto"):
        calls.append((language, engine))
        return PdfResult(
            sample,
            "searchable.pdf",
            metadata={"engine": engine, "language": language},
        )

    monkeypatch.setattr("app.main.ocr_pdf", fake_ocr)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/tools/ocr/jobs",
            files=[("files", ("scan.pdf", sample, "application/pdf"))],
            data={"ocr_language": "fra", "ocr_engine": "tesseract"},
        )
        assert resp.status_code in (200, 202)
        payload = resp.json()
        job_id = payload["id"]
        for _ in range(30):
            status_resp = client.get(f"/api/v1/jobs/{job_id}")
            assert status_resp.status_code == 200
            if status_resp.json()["status"] in {"completed", "failed"}:
                break
            time.sleep(0.05)
        assert status_resp.json()["status"] == "completed"
    assert calls == [("fra", "tesseract")]
