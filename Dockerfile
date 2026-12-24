FROM node:22-alpine AS frontend-builder
WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/root

RUN apt-get update \
    && for i in 1 2 3 4; do \
        apt-get -o Acquire::Retries=5 install -y --no-install-recommends \
            libgl1 libglx0 libglib2.0-0 libgomp1 libsm6 libxext6 libxrender1 \
            libreoffice-common libreoffice-writer libreoffice-calc libreoffice-impress libreoffice-draw \
            tesseract-ocr tesseract-ocr-eng ghostscript poppler-utils \
            fonts-dejavu-core fonts-liberation fontconfig curl \
        && break || sleep 2; \
    done \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir --upgrade pip setuptools wheel \
    && pip install --no-cache-dir -r requirements.txt \
    && soffice --version \
    && tesseract --version \
    && gs --version \
    && python -c "import ocrmypdf, pytesseract, pdfplumber, img2pdf; print('OCR, Ghostscript, pdfplumber & LibreOffice ready')"

COPY app/ ./app/
COPY --from=frontend-builder /app/static/ai ./app/static/ai

RUN mkdir -p /var/lib/paperforge/jobs /var/lib/paperforge/logs

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/api/v1/health || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "4"]
