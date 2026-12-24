from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Paperforge"
    environment: str = "development"
    data_dir: Path = Path("data")
    logs_dir: Path = Path("logs")
    monitor_password: str = "PaperforgeMonitor@2026"
    monitor_token_ttl_seconds: int = 3600
    monitor_signing_secret: str = "paperforge-monitor-secret-change-in-prod"
    log_max_bytes: int = 5 * 1024 * 1024
    log_backup_count: int = 5
    libreoffice_path: str = ""
    ocr_engine: str = "auto"
    max_upload_bytes: int = 100 * 1024 * 1024
    max_batch_files: int = 250
    max_batch_bytes: int = 500 * 1024 * 1024
    max_pdf_pages: int = 250
    chunk_size_bytes: int = 2 * 1024 * 1024
    job_retention_hours: int = 2
    batch_ttl_seconds: int = 1800
    task_timeout_seconds: int = 180
    pdf_worker_concurrency: int = 4
    office_worker_concurrency: int = 2
    ocr_worker_concurrency: int = 2
    html_worker_concurrency: int = 2
    redis_url: str = ""
    download_signing_secret: str = "paperforge-download-secret-change-in-prod"
    download_token_ttl_seconds: int = 900
    clamav_enabled: bool = False
    cors_origins: str = "http://localhost:8010,https://fmsstagging.vapstech.com:5008"

    # Optional S3-compatible storage. LocalStorage is used when these are absent.
    s3_bucket: str | None = None
    s3_endpoint_url: str | None = None
    s3_region: str = "us-east-1"

    model_config = SettingsConfigDict(env_file=".env", env_prefix="PAPERFORGE_", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    (settings.data_dir / "jobs").mkdir(parents=True, exist_ok=True)
    settings.logs_dir.mkdir(parents=True, exist_ok=True)
    return settings
