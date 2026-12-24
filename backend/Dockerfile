FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/backend

WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 resumeai \
    && useradd --system --uid 10001 --gid resumeai --create-home resumeai \
    && mkdir -p /var/lib/resumeai/private-resumes \
    && chown -R 10001:10001 /var/lib/resumeai

COPY pyproject.toml ./pyproject.toml
COPY alembic.ini ./alembic.ini
COPY backend ./backend
RUN python -m pip install --upgrade pip==26.3 \
    && python -m pip install '.[cloud]'

USER 10001:10001
EXPOSE 8000
CMD ["sh", "-c", "uvicorn app.main:app --app-dir /app/backend --host 0.0.0.0 --port ${PORT:-8000}"]
