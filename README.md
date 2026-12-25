# Paperforge & VAPS AI Document Intelligence (`FMS_PDF`)

A unified, **strictly stateless** document-processing platform built with **FastAPI**, **React + TypeScript + Vite + Tailwind CSS**, **LangGraph**, **PyMuPDF**, **pdf2docx**, **PaddleOCR**, and **Redis**, designed for standalone use and secure iframe embedding inside **VAPS FMS** (`https://fmsstagging.vapstech.com:5008/ai`).

---

## 1. Workspaces & Features

### A. PDF Tools (`/`)
28 tools organized into 6 categories with a 5-stage workflow (Upload → Configure → Real Progress Timeline → Result → Error Recovery), batch queues, resumable chunked uploads, and input/output integrity validation (`app/validation.py`):
- **Organize**: Merge PDF (with reordering), Split PDF, Organize PDF, Rotate PDF
- **Optimize**: Compress PDF
- **Convert**: PDF to Word (`pdf_to_docx_advanced.py` + `pdf_to_docx_qa.py` round-trip QA), PDF to Excel (`find_tables()`), PDF to PowerPoint, PDF to JPG, Images to PDF, Word/Excel/PowerPoint to PDF (LibreOffice headless in Docker + PyMuPDF fallback), HTML to PDF, PDF to PDF/A
- **Edit**: Edit PDF, Watermark PDF, Page Numbers, Sign PDF
- **Security**: Protect PDF (AES-256), Unlock PDF
- **Advanced**: OCR PDF (Tesseract / OCRmyPDF), Redact PDF, Compare PDF, Repair PDF, Extract Text, PDF Metadata, Extract Images

### B. AI Document Intelligence (`/ai`)
**Core AI Suite (6 Features):**
1. **AI Document Comparison** (`POST /api/v1/comparison/compare`) — PDF/DOCX deterministic + semantic diff, similarity %, report export.
2. **AI Data Extraction** (`POST /api/v1/extraction/extract`, `/bulk`) — PDF/DOCX/Images + PaddleOCR, custom templates, Excel/CSV/JSON export with page & confidence.
3. **AI Document Proofreading** (`POST /api/v1/proofreading/correct`, `/export`) — Grammar, spelling, punctuation, business tone, accept/reject suggestions, DOCX/PDF export.
4. **AI Smart Document Classification** (`POST /api/v1/classification/classify`, `/bulk`) — Document type, department, category, tags, confidence, folder recommendations (read-only; never auto-moves FMS files).
5. **AI Sensitive Data Detection & Redaction** (`POST /api/v1/redaction/detect`, `/apply`) — Aadhaar (Verhoeff), PAN, phone, email, bank account, IFSC, addresses, custom patterns; permanent PyMuPDF redaction + metadata scrub + verification pass.
6. **AI Document Generation** (`POST /api/v1/generation/create`, `/export`) — Letters, notices, circulars, reports, minutes, HR docs, policies; editable live preview + DOCX/PDF export without fabricating company info or signatures.

**Document Utilities (4 Retained Features):**
7. **AI Document Summary** (`POST /api/v1/summary/summarize`) — Fast synchronous path for files `<= 5 MB`, async for larger files.
8. **AI Ask My Documents** (`POST /api/v1/ask/index`, `/query`) — Stateless Q&A chat on 1–5 uploaded documents with page citations.
9. **AI Text-to-Speech** (`POST /api/v1/tts/synthesize`) — Google open-source `gTTS` MP3 audio in English & Indian languages.
10. **AI Document Translation** (`POST /api/v1/translation/translate`) — Indian-language **DOCX-only** translation via **Azure AI Translator** (`centralindia`) or **Google Open Source** (`deep-translator`).

### C. Project Monitor (`/monitor`)
Password-protected operational telemetry and encrypted audit vault (`app/monitoring.py`, configured via `PAPERFORGE_MONITOR_PASSWORD`, `PAPERFORGE_MONITOR_SIGNING_SECRET`, and `PAPERFORGE_MONITOR_TOKEN_TTL_SECONDS`):
- `POST /api/v1/monitor/unlock` — Authenticate and receive a short-lived monitor token (`X-Monitor-Token`).
- `GET /api/v1/monitor/summary` — Aggregated counts, status breakdown, and duration metrics.
- `GET /api/v1/monitor/logs` — Filtered HTTP, PDF tool, and AI operation logs.
- `GET /api/v1/monitor/export` — Export logs or encrypted vault entries (`?vault_only=true`).

---

## 2. Stateless Access & Multi-ERP Architecture (~10 ERPs)

- **Zero Persistent User/Document Data**: No login, no sessions, no chat history DB, no permanent file storage. Temporary files live in per-tenant/per-job directories under `AI_DOC_TEMP_DIR` and are deleted on completion and swept every 60 seconds (`AI_DOC_TEMP_SWEEP_INTERVAL_SECONDS=60`).
- **Standalone Access & Optional FMS JWT**: AI endpoints work standalone **without** an FMS access token — when no `Authorization: Bearer` header is provided, requests run under the default `"public"` tenant context with all features enabled (the frontend does not require `/api/v1/ai/dev-token`). When a Bearer token *is* sent (e.g., from VAPS FMS), `iss`, `aud`, `exp`, `mi_id`, and `allowed_features` are strictly validated (`401` on invalid/expired/wrong-audience tokens, `403` on unauthorized features). Tenant-bound HMAC download tokens (`?dt=`) and per-tenant sliding-window rate limits (`AI_DOC_TENANT_RPM=60`, `AI_DOC_TENANT_MAX_CONCURRENT=5`, `AI_DOC_GLOBAL_HEAVY_CONCURRENCY=8`) remain active.
- **Deployment Note**: Because unauthenticated `/ai` requests share the `"public"` tenant context, restrict public access at the network or reverse-proxy level (VPN, internal network, or Nginx auth) if LLM/translator API keys are configured.
- **LLM Resilience**: Groq primary LLM (`AI_DOC_GROQ_API_KEY`) with transient `429`/`503` backoff and automatic failover to **OpenRouter** (`AI_DOC_LLM_FALLBACK_PROVIDER=openrouter`, `nvidia/nemotron-3.5-lightning:free` with reasoning enabled).

---

## 3. Project Structure

```text
FMS_PDF/
├── app/
│   ├── main.py                  # FastAPI entrypoint (same-origin, CSP frame-ancestors, 60s temp sweeper)
│   ├── config.py                # Paperforge settings
│   ├── pdf_ops.py / advanced_ops.py / jobs.py / storage.py
│   ├── pdf_to_docx_advanced.py / pdf_to_docx_qa.py  # High-fidelity PDF-to-DOCX + round-trip QA
│   ├── conversions_advanced.py / ai_conversion_enhancer.py  # Office/HTML/image conversion + OpenCV/ML polish
│   ├── batch.py / orchestrator.py / validation.py   # Batch jobs, worker queues, chunked upload & integrity checks
│   ├── monitoring.py            # Password-protected logs & encrypted audit vault
│   ├── static/ai/               # Built React + Vite + Tailwind frontend bundle
│   └── ai/
│       ├── config.py            # AI_DOC_* settings
│       ├── schemas.py           # Pydantic models
│       ├── router.py            # Combined /api/v1/* AI routers
│       ├── api/                 # summary, ask, comparison, extraction, proofreading, classification, redaction, generation, tts, translation, jobs
│       ├── services/            # Feature services, parser, PaddleOCR wrapper
│       ├── agents/              # Groq + OpenRouter fallback LLM provider
│       ├── security/            # FMS JWT validation, signed download tokens, per-tenant rate limiter
│       ├── utils/               # Stateless temp job workspace & TTL cleanup
│       └── workers/             # Async Redis (TTL-only) ephemeral job coordinator
├── frontend/                    # React + TypeScript + Vite + Tailwind UI
├── tests/                       # Paperforge + AI feature, security, cleanup, and 10-ERP concurrency tests
├── docker-compose.yml           # Redis (healthchecked) + Paperforge/AI (127.0.0.1:8010:8000, 4 workers, tmpfs)
├── Dockerfile                   # Multi-stage Node 22 + Python 3.12 + LibreOffice + PaddleOCR
├── .env.example
└── requirements.txt
```

---

## 4. Run Locally (Development)

### 1. Configure Environment
```powershell
Copy-Item .env.example .env
# Edit .env and set AI_DOC_GROQ_API_KEY, AI_DOC_LLM_FALLBACK_API_KEY, AI_DOC_AZURE_TRANSLATOR_KEY, etc.
```

### 2. Backend
```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
.\.venv\Scripts\uvicorn.exe app.main:app --reload --reload-dir app --port 8010
```

### 3. Frontend Build
```powershell
cd frontend
npm.cmd install
npm.cmd run build
cd ..
```

Open `http://localhost:8010/` (PDF Tools), `http://localhost:8010/ai` (AI Document Intelligence), or `http://localhost:8010/monitor` (Project Monitor).

---

## 5. Run with Docker Compose (Production behind Host Nginx)

`docker-compose.yml` runs ephemeral `redis` (with healthcheck) and `paperforge` (4 Uvicorn workers, headless LibreOffice, Tesseract OCR, Ghostscript PDF/A, `pdfplumber`, `tmpfs` `/tmp/ai_doc_jobs`) bound to `127.0.0.1:8010:8000` for your host Nginx reverse proxy (`/etc/nginx/sites-available/fms` on port `5008` SSL):

```powershell
docker compose up --build -d
```

### Worker Queues & Stateless Conversion Configuration
- `PAPERFORGE_PDF_WORKER_CONCURRENCY` (default `4`): PyMuPDF, Split, Merge, PDF/A, Image extraction.
- `PAPERFORGE_OFFICE_WORKER_CONCURRENCY` (default `2`): Headless LibreOffice (`DOC/DOCX/ODT/RTF`, `XLS/XLSX/ODS`, `PPT/PPTX/ODP`).
- `PAPERFORGE_OCR_WORKER_CONCURRENCY` (default `2`): Tesseract/OCRmyPDF & scanned document pipelines.
- `PAPERFORGE_HTML_WORKER_CONCURRENCY` (default `2`): SSRF-safe URL fetch, HTML/Playwright/PyMuPDF Story rendering.
- `PAPERFORGE_MAX_BATCH_FILES` (default `250`), `PAPERFORGE_MAX_BATCH_BYTES` (default `500 MB`), `PAPERFORGE_MAX_PDF_PAGES` (default `250`).
- `PAPERFORGE_BATCH_TTL_SECONDS` (default `1800`): Automatic Redis + disk cleanup for stateless batches and expiring signed download tokens (`?dt=`).

### Batch, Chunked Upload & Orchestrator API Endpoints
- `GET /api/v1/orchestrator/queues` — Live queue worker stats and configured file/batch/page limits.
- `POST /api/v1/uploads/chunks/init` — Initialize a resumable chunked upload session (`{ tool, filename, total_size, total_chunks }`).
- `PUT /api/v1/uploads/chunks/{upload_id}/{chunk_index}` — Upload individual binary chunks (`multipart/form-data`).
- `POST /api/v1/uploads/chunks/{upload_id}/complete` — Reassemble and validate staged upload, returning `{ staged_key, filename, size_bytes }`.
- `POST /api/v1/batches` — Create and dispatch a stateless multi-file conversion batch (`files` and/or `staged_items` JSON).
- `GET /api/v1/batches/{batch_id}` — Poll live batch and per-file task progress (`queued | processing | completed | partial | failed | cancelled`); supports browser-refresh reconnection within TTL.
- `POST /api/v1/batches/{batch_id}/retry?task_id=...` — Retry all failed tasks or one specific `task_id`.
- `POST /api/v1/batches/{batch_id}/cancel?task_id=...` — Cancel all queued tasks or one specific `task_id`.
- `GET /api/v1/batches/{batch_id}/zip?dt=...` — Download all completed files in the batch as a single ZIP archive.
- `GET /api/v1/batches/{batch_id}/report?format=csv|json&dt=...` — Download batch status & failure report.
- `GET /api/v1/batches/{batch_id}/items/{task_id}/result` & `/preview` — Download or preview individual batch task outputs.
- `DELETE /api/v1/batches/{batch_id}` — Immediately purge temporary batch files and metadata.

---

## 6. VAPS FMS Iframe Integration

Sending `payload.token` is **optional** — omit it for standalone/public mode, or include a short-lived FMS JWT to enforce per-tenant isolation, `allowedFeatures`, and rate limits:

```html
<iframe
  id="vaps-ai-frame"
  src="https://fmsstagging.vapstech.com:5008/ai"
  width="100%"
  height="900"
  frameborder="0"
  style="border: 0; width: 100%; display: block;"
></iframe>

<script>
  const AI_ORIGIN = "https://fmsstagging.vapstech.com:5008";
  const iframe = document.getElementById("vaps-ai-frame");

  window.addEventListener("message", (event) => {
    if (event.origin !== AI_ORIGIN) return;
    const { type, payload } = event.data || {};
    if (type === "APPLICATION_READY") {
      iframe.contentWindow.postMessage(
        {
          type: "INIT_APPLICATION",
          correlationId: crypto.randomUUID(),
          payload: {
            token: "<SHORT_LIVED_FMS_JWT>",
            miId: "<TENANT_MI_ID>",
            userId: "<USER_ID>",
            allowedFeatures: [
              "comparison", "extraction", "proofreading", "classification",
              "redaction", "generation", "summary", "ask", "tts", "translation"
            ],
            theme: "light",
            language: "en"
          }
        },
        AI_ORIGIN
      );
    } else if (type === "RESIZE_REQUESTED" && payload?.height) {
      iframe.style.height = `${payload.height}px`;
    }
  });
</script>
```

---

## 7. Automated Tests

```powershell
# Backend tests (57 tests: PDF tools, advanced PDF-to-DOCX/OCR, batch orchestrator, monitoring, AI features, security/cleanup, 10-ERP concurrency)
.\.venv\Scripts\python.exe -m pytest tests -v

# Frontend tests & production build
cd frontend
npm.cmd run test
npm.cmd run build
```
