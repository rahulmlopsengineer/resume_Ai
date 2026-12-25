"""Private storage adapters. Object keys are generated internally and never expose paths."""

from contextlib import contextmanager
import logging
import os
from pathlib import Path
import shutil
import tempfile
from typing import Any, BinaryIO, Iterator
from urllib.parse import urlsplit
from uuid import uuid4

from app.core.config import settings

logger = logging.getLogger("resumeai.storage")


def storage_root() -> Path:
    root = Path(settings.resume_storage_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def new_storage_key(suffix: str) -> str:
    return f"{uuid4().hex}{suffix}"


def storage_path(key: str) -> Path:
    """Return a validated local path (compatibility helper for local-only callers/tests)."""
    root = storage_root()
    if Path(key).name != key or key in {"", ".", "..", "deleted"}:
        raise ValueError("Invalid storage key")
    path = (root / key).resolve()
    if path.parent != root:
        raise ValueError("Invalid storage key")
    return path


def _endpoint_hostname(endpoint_url: str | None = None) -> str:
    raw = (
        settings.storage_endpoint_url if endpoint_url is None else endpoint_url
    ).strip()
    if not raw:
        return ""
    parsed = urlsplit(raw if "://" in raw else f"https://{raw}")
    return (parsed.hostname or "").casefold()


def _is_cloudflare_r2_endpoint(endpoint_url: str | None = None) -> bool:
    """Return True when the configured S3 endpoint targets Cloudflare R2."""
    host = _endpoint_hostname(endpoint_url)
    if not host:
        return False
    return host == "r2.cloudflarestorage.com" or host.endswith(
        ".r2.cloudflarestorage.com"
    )


def _is_tigris_endpoint(endpoint_url: str | None = None) -> bool:
    """Return True when the configured S3 endpoint targets Tigris Object Storage."""
    host = _endpoint_hostname(endpoint_url)
    if not host:
        return False
    return (
        host == "t3.storage.dev"
        or host.endswith(".t3.storage.dev")
        or host == "fly.storage.tigris.dev"
        or host.endswith(".fly.storage.tigris.dev")
    )


def _s3_upload_extra_args() -> dict[str, str] | None:
    """Return S3 upload ExtraArgs; omit SSE-S3 header for R2 and Tigris.

    Cloudflare R2 and Tigris automatically encrypt stored objects at rest using
    provider-managed encryption keys; R2 rejects SSE-S3 headers and Tigris does
    not apply SSE-S3/SSE-KMS headers or support bucket encryption config APIs.
    """
    if _is_cloudflare_r2_endpoint() or _is_tigris_endpoint():
        return None
    return {"ServerSideEncryption": "AES256"}


def _tigris_boto_config():
    from botocore.config import Config

    return Config(
        s3={"addressing_style": "virtual"},
        request_checksum_calculation="when_required",
        response_checksum_validation="when_required",
    )


def _s3_client():
    try:
        import boto3
    except ImportError as exc:
        raise RuntimeError(
            "S3 storage requires the optional cloud dependencies."
        ) from exc
    client_kwargs: dict[str, Any] = {
        "region_name": settings.storage_region,
        "endpoint_url": settings.storage_endpoint_url or None,
        "aws_access_key_id": settings.storage_access_key or None,
        "aws_secret_access_key": settings.storage_secret_key or None,
    }
    if _is_tigris_endpoint():
        client_kwargs["config"] = _tigris_boto_config()
    return boto3.client("s3", **client_kwargs)


def put_file(source: str | Path, key: str) -> None:
    if settings.storage_provider == "local":
        target = storage_path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        if os.name != "nt":
            target.chmod(0o600)
        logger.info("storage_write_complete provider=local")
        return
    extra_args = _s3_upload_extra_args()
    upload_kwargs: dict[str, Any] = {"ExtraArgs": extra_args} if extra_args else {}
    _s3_client().upload_file(
        str(source),
        settings.storage_bucket,
        key,
        **upload_kwargs,
    )
    logger.info("storage_write_complete provider=s3")


def delete_object(key: str) -> None:
    if settings.storage_provider == "local":
        storage_path(key).unlink(missing_ok=True)
    else:
        _s3_client().delete_object(Bucket=settings.storage_bucket, Key=key)
    logger.info("storage_delete_complete provider=%s", settings.storage_provider)


def object_exists(key: str) -> bool:
    if settings.storage_provider == "local":
        return storage_path(key).is_file()
    try:
        _s3_client().head_object(Bucket=settings.storage_bucket, Key=key)
        return True
    except Exception:
        return False


@contextmanager
def local_processing_path(key: str) -> Iterator[Path]:
    """Yield a private local file for parsers; S3 downloads are removed on exit."""
    if settings.storage_provider == "local":
        yield storage_path(key)
        return
    suffix = Path(key).suffix
    handle = tempfile.NamedTemporaryFile(
        prefix="resumeai-", suffix=suffix, delete=False
    )
    path = Path(handle.name)
    handle.close()
    try:
        _s3_client().download_file(settings.storage_bucket, key, str(path))
        if os.name != "nt":
            path.chmod(0o600)
        yield path
    finally:
        path.unlink(missing_ok=True)


def stream_object(key: str, chunk_size: int = 64 * 1024) -> Iterator[bytes]:
    if settings.storage_provider == "local":
        with storage_path(key).open("rb") as source:
            logger.info("storage_read_started provider=local")
            while chunk := source.read(chunk_size):
                yield chunk
        return
    response = _s3_client().get_object(Bucket=settings.storage_bucket, Key=key)
    logger.info("storage_read_started provider=s3")
    body: BinaryIO = response["Body"]
    try:
        while chunk := body.read(chunk_size):
            yield chunk
    finally:
        body.close()


def storage_healthcheck() -> bool:
    if settings.storage_provider == "local":
        return storage_root().is_dir() and storage_root().is_absolute()
    _s3_client().head_bucket(Bucket=settings.storage_bucket)
    return True
