import os
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "AI Resume Intelligence & Shortlisting Platform"
    app_env: str = "development"
    database_url: str = "sqlite:///./resumeai.db"
    direct_database_url: str = ""
    api_v1_prefix: str = "/api/v1"
    log_level: str = "INFO"
    ingestion_api_token: str = ""
    ingestion_user_id: str = "00000000-0000-0000-0000-000000000001"
    frontend_url: str = "http://localhost:3000"
    storage_provider: str = "local"
    resume_storage_dir: str = str(
        Path(os.getenv("LOCALAPPDATA", Path.home() / ".local" / "share"))
        / "ResumeAI"
        / "private-resumes"
    )
    storage_bucket: str = ""
    storage_region: str = ""
    storage_endpoint_url: str = ""
    storage_access_key: str = ""
    storage_secret_key: str = ""
    max_upload_files: int = 25
    max_upload_bytes: int = 10 * 1024 * 1024
    max_document_pages: int = 200
    max_docx_uncompressed_bytes: int = 50 * 1024 * 1024
    max_task_attempts: int = 3
    task_retry_base_seconds: int = 2
    worker_task_timeout_seconds: int = 900
    resume_retention_days: int = 365
    max_request_body_bytes: int = 15 * 1024 * 1024
    rate_limit_per_minute: int = 120
    resume_ocr_backend: str = "legacy"
    liteparse_model_dir: str = str(
        Path(os.getenv("LOCALAPPDATA", Path.home() / ".cache"))
        / "liteparse"
        / "models"
    )
    ocr_minimum_page_text_chars: int = 40
    ocr_max_concurrent_jobs: int = 1
    ocr_queue_wait_timeout_seconds: int = 600
    ocr_processing_timeout_seconds: int = 600
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    llm_request_timeout_seconds: int = 20
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_api_key: str = ""
    groq_default_model: str = "llama-3.3-70b-versatile"
    ai_credentials_secret: str = ""
    ai_credentials_previous_secrets: str = ""
    auth_signing_secret: str = ""
    auth_mode: str = "hybrid"
    session_ttl_minutes: int = 480
    allowed_frontend_origins: str = ""
    deployment_mode: str = "local"
    model_admin_api_token: str = ""
    ollama_base_url: str = "http://127.0.0.1:11434"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @model_validator(mode="after")
    def validate_runtime_configuration(self):
        if self.app_env not in {"development", "test", "production"}:
            raise ValueError("APP_ENV must be development, test, or production.")
        if self.storage_provider not in {"local", "s3"}:
            raise ValueError("STORAGE_PROVIDER must be local or s3.")
        if self.log_level.upper() not in {
            "DEBUG",
            "INFO",
            "WARNING",
            "ERROR",
            "CRITICAL",
        }:
            raise ValueError(
                "LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR, or CRITICAL."
            )
        if self.resume_ocr_backend not in {"legacy", "tesseract", "ocria-nano"}:
            raise ValueError(
                "RESUME_OCR_BACKEND must be legacy, tesseract, or ocria-nano."
            )
        if self.ocr_minimum_page_text_chars < 1 or self.ocr_minimum_page_text_chars > 500:
            raise ValueError("OCR_MINIMUM_PAGE_TEXT_CHARS must be from 1 to 500.")
        if self.ocr_max_concurrent_jobs != 1:
            raise ValueError("OCR_MAX_CONCURRENT_JOBS is currently limited to 1.")
        if self.ocr_queue_wait_timeout_seconds < 1 or self.ocr_queue_wait_timeout_seconds > 3600:
            raise ValueError("OCR_QUEUE_WAIT_TIMEOUT_SECONDS must be from 1 to 3600.")
        if self.ocr_processing_timeout_seconds < 1 or self.ocr_processing_timeout_seconds > 3600:
            raise ValueError("OCR_PROCESSING_TIMEOUT_SECONDS must be from 1 to 3600.")
        if self.ocr_processing_timeout_seconds >= self.worker_task_timeout_seconds:
            raise ValueError("OCR_PROCESSING_TIMEOUT_SECONDS must be less than WORKER_TASK_TIMEOUT_SECONDS.")
        if (
            self.llm_request_timeout_seconds < 1
            or self.llm_request_timeout_seconds > 120
        ):
            raise ValueError("LLM_REQUEST_TIMEOUT_SECONDS must be from 1 to 120.")
        llm_fields = (self.llm_base_url, self.llm_api_key, self.llm_model)
        if any(llm_fields) and not all(llm_fields):
            raise ValueError(
                "Configure LLM_BASE_URL, LLM_API_KEY, and LLM_MODEL together."
            )
        if self.llm_base_url:
            llm_url = urlsplit(self.llm_base_url)
            if (
                llm_url.scheme not in {"http", "https"}
                or not llm_url.hostname
                or llm_url.username is not None
                or llm_url.password is not None
                or llm_url.query
                or llm_url.fragment
                or any(char in self.llm_base_url for char in "\r\n")
            ):
                raise ValueError(
                    "LLM_BASE_URL must be a valid HTTP(S) base URL without embedded credentials."
                )
            private_hosts = {"localhost", "127.0.0.1", "::1"}
            if (
                self.app_env == "production" or self.llm_api_key
            ) and llm_url.scheme != "https" and llm_url.hostname not in private_hosts:
                raise ValueError(
                    "LLM_BASE_URL must use HTTPS when sending an API key to a remote provider."
                )
        if not self.ollama_base_url.startswith(("http://", "https://")) or any(
            char in self.ollama_base_url for char in "\r\n"
        ):
            raise ValueError("OLLAMA_BASE_URL must be an HTTP or HTTPS URL.")
        if self.deployment_mode not in {"local", "cloud"}:
            raise ValueError("DEPLOYMENT_MODE must be local or cloud.")
        if self.auth_mode not in {"hybrid", "multi_user", "token"}:
            raise ValueError("AUTH_MODE must be hybrid, multi_user, or token.")
        if self.session_ttl_minutes < 5 or self.session_ttl_minutes > 43200:
            raise ValueError("SESSION_TTL_MINUTES must be from 5 to 43200.")
        if self.groq_base_url:
            groq_url = urlsplit(self.groq_base_url)
            if (
                groq_url.scheme not in {"http", "https"}
                or not groq_url.hostname
                or groq_url.username is not None
                or groq_url.password is not None
                or any(char in self.groq_base_url for char in "\r\n")
            ):
                raise ValueError("GROQ_BASE_URL must be a valid HTTP(S) URL.")
        if self.app_env == "production":
            if len(
                self.ingestion_api_token
            ) < 32 or self.ingestion_api_token.casefold().startswith("replace-with"):
                raise ValueError(
                    "Production requires INGESTION_API_TOKEN with at least 32 characters."
                )
            if not self.database_url.startswith(
                ("postgres://", "postgresql://", "postgresql+psycopg://")
            ):
                raise ValueError("Production requires a PostgreSQL DATABASE_URL.")
            if self.direct_database_url and not self.direct_database_url.startswith(
                ("postgres://", "postgresql://", "postgresql+psycopg://")
            ):
                raise ValueError("DIRECT_DATABASE_URL must be a PostgreSQL URL.")
            if self.frontend_url == "http://localhost:3000":
                raise ValueError("Production requires an explicit FRONTEND_URL.")
            if not self.frontend_url.startswith("https://"):
                raise ValueError("Production FRONTEND_URL must use HTTPS.")
            if self.auth_mode in {"multi_user", "hybrid"} and (
                len(self.auth_signing_secret) < 32
                or self.auth_signing_secret.casefold().startswith("replace-with")
            ):
                raise ValueError(
                    "Production requires AUTH_SIGNING_SECRET with at least 32 characters."
                )
            if (
                len(self.ai_credentials_secret) < 32
                or self.ai_credentials_secret.casefold().startswith("replace-with")
            ):
                raise ValueError(
                    "Production requires AI_CREDENTIALS_SECRET with at least 32 characters."
                )
            if self.storage_provider == "s3" and (
                not self.storage_bucket or not self.storage_region
            ):
                raise ValueError(
                    "S3 storage requires STORAGE_BUCKET and STORAGE_REGION."
                )
        return self


settings = Settings()
