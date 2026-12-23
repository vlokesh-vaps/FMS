from __future__ import annotations

import io
import pymupdf as fitz
from docx import Document as DocxDocument
from fastapi.testclient import TestClient

from app.ai.security.auth import issue_dev_token
from app.main import app

client = TestClient(app)


def _headers(mi_id: str = "tenant-test") -> dict[str, str]:
    return {"Authorization": f"Bearer {issue_dev_token(mi_id=mi_id)}"}


def _make_pdf(text: str, metadata: dict | None = None) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text, fontsize=11)
    if metadata:
        doc.set_metadata(metadata)
    data = doc.tobytes()
    doc.close()
    return data


def _make_docx(paragraphs: list[str]) -> bytes:
    doc = DocxDocument()
    for p in paragraphs:
        doc.add_paragraph(p)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_ai_summary_sync_and_download():
    pdf = _make_pdf("VAPS FMS Quarterly Review.\nRevenue increased by 18 percent.\nNext step: finalize audit.")
    res = client.post(
        "/api/v1/summary/summarize",
        headers=_headers(),
        files={"file": ("quarterly.pdf", pdf, "application/pdf")},
        data={"detail_level": "standard", "export_format": "pdf"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["sync"] is True
    assert body["status"] == "completed"
    assert body["download_url"]

    dl = client.get(body["download_url"], headers=_headers())
    assert dl.status_code == 200
    assert dl.content.startswith(b"%PDF-")

    # Cross-tenant download must fail
    dl_other = client.get(body["download_url"], headers=_headers("other-tenant"))
    assert dl_other.status_code == 403


def test_ai_ask_my_documents_stateless():
    pdf = _make_pdf("The annual compliance deadline is December 31, 2026. Contact compliance@vapstech.com.")
    idx_res = client.post(
        "/api/v1/ask/index",
        headers=_headers(),
        files=[("files", ("policy.pdf", pdf, "application/pdf"))],
    )
    assert idx_res.status_code == 200
    job_id = idx_res.json()["job_id"]

    q_res = client.post(
        "/api/v1/ask/query",
        headers=_headers(),
        json={"job_id": job_id, "question": "When is the compliance deadline?", "history": []},
    )
    assert q_res.status_code == 200
    assert "2026" in q_res.json()["answer"] or "December" in q_res.json()["answer"]


def test_ai_comparison_pdf_vs_docx():
    pdf = _make_pdf("Clause 1: Payment due in 30 days.\nClause 2: Governing law is India.")
    docx = _make_docx(["Clause 1: Payment due in 45 days.", "Clause 2: Governing law is India."])
    res = client.post(
        "/api/v1/comparison/compare",
        headers=_headers(),
        files={
            "file_a": ("v1.pdf", pdf, "application/pdf"),
            "file_b": ("v2.docx", docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        },
        data={"export_format": "docx"},
    )
    assert res.status_code == 200
    data = res.json()["result"]
    assert 0 < data["similarity_percentage"] < 100
    assert data["stats"]["modified"] >= 1


def test_ai_extraction_and_classification():
    pdf = _make_pdf("Invoice No: INV-2026-09\nDate: 12/10/2026\nAmount: INR 45,000\nEmail: billing@vapstech.com")
    ext_res = client.post(
        "/api/v1/extraction/extract",
        headers=_headers(),
        files={"file": ("invoice.pdf", pdf, "application/pdf")},
        data={"template_type": "invoice", "custom_fields": "Invoice No", "export_format": "xlsx"},
    )
    assert ext_res.status_code == 200
    assert ext_res.json()["result"]["total_records"] >= 3

    cls_res = client.post(
        "/api/v1/classification/classify",
        headers=_headers(),
        files={"file": ("invoice.pdf", pdf, "application/pdf")},
    )
    assert cls_res.status_code == 200
    assert cls_res.json()["result"]["auto_moved_in_fms"] is False


def test_ai_proofreading_and_export():
    docx = _make_docx(["Teh managment will recieve teh report untill Friday."])
    res = client.post(
        "/api/v1/proofreading/correct",
        headers=_headers(),
        files={"file": ("draft.docx", docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"tone": "business"},
    )
    assert res.status_code == 200
    result = res.json()["result"]
    assert result["suggestion_count"] >= 1

    exp = client.post(
        "/api/v1/proofreading/export",
        headers=_headers(),
        json={
            "original_text": result["original_text"],
            "suggestions": [{"original": s["original"], "corrected": s["corrected"], "accepted": True} for s in result["suggestions"]],
            "output_format": "docx",
            "title": "Clean Draft",
        },
    )
    assert exp.status_code == 200
    assert exp.json()["download_url"]


def test_ai_permanent_redaction_and_verification():
    sensitive_pdf = _make_pdf(
        "Employee PAN: ABCDE1234F\nEmail: secret.user@vapstech.com\nIFSC: HDFC0001234",
        metadata={"author": "Confidential HR", "title": "Secret Salary Sheet"},
    )
    det = client.post(
        "/api/v1/redaction/detect",
        headers=_headers(),
        files={"file": ("pii.pdf", sensitive_pdf, "application/pdf")},
    )
    assert det.status_code == 200
    det_body = det.json()
    findings = det_body["result"]["findings"]
    assert any(f["category"] == "pan" for f in findings)
    assert any(f["category"] == "email" for f in findings)

    app_res = client.post(
        "/api/v1/redaction/apply",
        headers=_headers(),
        json={"job_id": det_body["job_id"], "entities": findings, "custom_terms": []},
    )
    assert app_res.status_code == 200
    ver = app_res.json()["result"]["verification"]
    assert ver["verified_permanent"] is True
    assert ver["remaining_occurrences"] == 0
    assert ver["metadata_scrubbed"] is True

    dl = client.get(app_res.json()["download_url"], headers=_headers())
    assert dl.status_code == 200
    with fitz.open(stream=dl.content, filetype="pdf") as sanitized:
        txt = "\n".join(p.get_text("text") for p in sanitized)
        assert "ABCDE1234F" not in txt
        assert "secret.user@vapstech.com" not in txt
        assert not sanitized.metadata.get("author")


def test_ai_tts_synthesize_and_download(monkeypatch):
    def fake_write_to_fp(self, fp):
        fp.write(b"ID3\x03\x00\x00\x00\x00\x00\x00FAKE_MP3_STREAM")

    monkeypatch.setattr("app.ai.services.tts_service.gTTS.write_to_fp", fake_write_to_fp)

    res = client.post(
        "/api/v1/tts/synthesize",
        headers=_headers(),
        data={"text": "Welcome to VAPS FMS document intelligence.", "language": "en", "slow": "false"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["feature"] == "tts"
    assert body["result"]["provider"] == "gtts"
    assert body["download_url"]

    dl = client.get(body["download_url"], headers=_headers())
    assert dl.status_code == 200
    assert dl.content.startswith(b"ID3")

    dl_other = client.get(body["download_url"], headers=_headers("other-tenant"))
    assert dl_other.status_code == 403


def test_ai_translation_docx_only_and_indian_languages(monkeypatch):
    # Reject non-DOCX (PDF) uploads
    pdf = _make_pdf("Hello world")
    bad = client.post(
        "/api/v1/translation/translate",
        headers=_headers(),
        files={"file": ("doc.pdf", pdf, "application/pdf")},
        data={"source_language": "en", "target_language": "hi"},
    )
    assert bad.status_code == 400

    # Translate DOCX paragraphs & table
    monkeypatch.setattr(
        "app.ai.services.translation_service.GoogleTranslator.translate",
        lambda self, text: f"[HI] {text}",
    )

    doc = DocxDocument()
    doc.add_paragraph("Annual Academic Calendar")
    tbl = doc.add_table(rows=1, cols=2)
    tbl.cell(0, 0).text = "Term"
    tbl.cell(0, 1).text = "Start Date"
    buf = io.BytesIO()
    doc.save(buf)

    res = client.post(
        "/api/v1/translation/translate",
        headers=_headers(),
        files={"file": ("calendar.docx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"source_language": "en", "target_language": "hi", "provider": "google"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["result"]["target_language"] == "hi"
    assert body["result"]["paragraphs_translated"] == 1
    assert body["result"]["tables_translated"] == 1
    assert body["result"]["provider"] == "google-translator"

    dl = client.get(body["download_url"], headers=_headers())
    assert dl.status_code == 200
    translated_doc = DocxDocument(io.BytesIO(dl.content))
    assert translated_doc.paragraphs[0].text == "[HI] Annual Academic Calendar"
    assert translated_doc.tables[0].cell(0, 0).text == "[HI] Term"

    # Also verify Azure Translator provider path
    class _FakeResp:
        def raise_for_status(self):
            return None

        def json(self):
            return [
                {"translations": [{"text": "[AZ-TA] Annual Academic Calendar"}]},
                {"translations": [{"text": "[AZ-TA] Term"}]},
                {"translations": [{"text": "[AZ-TA] Start Date"}]},
            ]

    monkeypatch.setattr("app.ai.services.translation_service.httpx.Client.post", lambda self, *a, **kw: _FakeResp())
    az_res = client.post(
        "/api/v1/translation/translate",
        headers=_headers(),
        files={"file": ("calendar.docx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"source_language": "en", "target_language": "ta", "provider": "azure"},
    )
    assert az_res.status_code == 200
    az_body = az_res.json()
    assert az_body["result"]["provider"].startswith("azure-translator:")
    az_dl = client.get(az_body["download_url"], headers=_headers())
    assert DocxDocument(io.BytesIO(az_dl.content)).paragraphs[0].text == "[AZ-TA] Annual Academic Calendar"


def test_openrouter_fallback_llm_configuration(monkeypatch):
    from app.ai.agents.llm_provider import invoke_llm_text
    from app.ai.config import AISettings

    captured = {}

    class _FakeLLM:
        def invoke(self, messages):
            class _Resp:
                content = "OpenRouter reasoning response"
            return _Resp()

    def _fake_chat_openai(**kwargs):
        captured.update(kwargs)
        return _FakeLLM()

    monkeypatch.setattr("langchain_openai.ChatOpenAI", _fake_chat_openai)
    cfg = AISettings(
        groq_api_key="",
        llm_fallback_provider="openrouter",
        llm_fallback_api_key="sk-or-test",
        llm_fallback_base_url="https://openrouter.ai/api/v1",
        llm_fallback_model="nvidia/nemotron-3.5-lightning:free",
        llm_fallback_reasoning=True,
    )
    text, provider = invoke_llm_text("sys", "user", settings=cfg)
    assert text == "OpenRouter reasoning response"
    assert provider == "fallback:nvidia/nemotron-3.5-lightning:free"
    assert captured["base_url"] == "https://openrouter.ai/api/v1"
    assert captured["extra_body"] == {"reasoning": {"enabled": True}}


def test_ai_generation_and_export():
    res = client.post(
        "/api/v1/generation/create",
        headers=_headers(),
        json={
            "document_type": "notice",
            "instructions": "Draft an annual maintenance window notice for Saturday 10 PM.",
            "template_name": "standard",
            "tone": "formal",
            "context_details": "Window: Saturday 10 PM to Sunday 2 AM.",
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["feature"] == "generation"
    assert "maintenance" in body["result"]["content"].lower()

    exp = client.post(
        "/api/v1/generation/export",
        headers=_headers(),
        json={
            "title": body["result"]["title"],
            "content": body["result"]["content"],
            "output_format": "docx",
        },
    )
    assert exp.status_code == 200
    assert exp.json()["download_url"]
