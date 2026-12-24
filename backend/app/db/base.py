from urllib.parse import urlsplit

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import settings


class Base(DeclarativeBase):
    pass


def normalize_database_url(raw_url: str) -> str:
    """Normalize postgres:// and postgresql:// URIs to the psycopg 3 driver."""
    url = (raw_url or "").strip()
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+psycopg://", 1)
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


def database_connect_args(normalized_url: str) -> dict[str, object]:
    """Build driver-safe connection args, including Neon pooler compatibility."""
    if normalized_url.startswith("sqlite"):
        return {"check_same_thread": False}
    host = (urlsplit(normalized_url).hostname or "").casefold()
    args: dict[str, object] = {}
    if "-pooler." in host:
        # Neon pooled endpoints use PgBouncer transaction pooling; disable server-side
        # prepared statements to avoid DuplicatePreparedStatement errors.
        args["prepare_threshold"] = None
    return args


database_url = normalize_database_url(settings.database_url)
connect_args = database_connect_args(database_url)
engine_options: dict[str, object] = {"pool_pre_ping": True}
if not database_url.startswith("sqlite"):
    engine_options.update(pool_size=5, max_overflow=10, pool_recycle=1800)
engine = create_engine(database_url, connect_args=connect_args, **engine_options)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
