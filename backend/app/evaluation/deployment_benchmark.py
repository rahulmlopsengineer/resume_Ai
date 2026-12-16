"""Small synthetic local smoke benchmark; it is not a production capacity test."""

from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
import statistics
import tempfile
import time
import tracemalloc
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api import routes
from app.core.config import settings
from app.db.base import Base
from app.ingestion.parser import parse_document
from app.main import app
from app.models.entities import TaskStatus
from app import worker


def _pdf_bytes(text: str) -> bytes:
    output = BytesIO()
    document = canvas.Canvas(output)
    document.drawString(60, 720, text)
    document.save()
    return output.getvalue()


def _summary(samples: list[float]) -> dict:
    ordered = sorted(samples)
    return {
        "samples": len(ordered),
        "median_ms": round(statistics.median(ordered) * 1000, 3),
        "p95_ms": round(
            ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))] * 1000, 3
        ),
        "throughput_per_second": round(len(ordered) / sum(ordered), 2)
        if sum(ordered)
        else None,
    }


def run(upload_count: int = 10, concurrent_requests: int = 80) -> dict:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    previous = {
        "routes.SessionLocal": routes.SessionLocal,
        "worker.SessionLocal": worker.SessionLocal,
        "ingestion_api_token": settings.ingestion_api_token,
        "ingestion_user_id": settings.ingestion_user_id,
        "resume_storage_dir": settings.resume_storage_dir,
    }
    tracemalloc.start()
    try:
        routes.SessionLocal = factory
        worker.SessionLocal = factory
        settings.ingestion_api_token = "synthetic-benchmark-token"
        settings.ingestion_user_id = str(uuid4())
        with tempfile.TemporaryDirectory(prefix="resumeai-benchmark-") as directory:
            settings.resume_storage_dir = str(Path(directory) / "private")
            resume_texts = [
                f"Synthetic engineer {index} built Python and PostgreSQL reporting pipelines with tests and documentation."
                for index in range(upload_count)
            ]
            contents = [_pdf_bytes(text) for text in resume_texts]
            client = TestClient(app)
            headers = {"Authorization": "Bearer synthetic-benchmark-token"}
            created = client.post(
                "/api/v1/jobs",
                headers=headers,
                json={
                    "title": "Synthetic benchmark",
                    "description": "Python PostgreSQL engineer",
                    "requirements": [
                        {"text": "Python", "kind": "required", "importance": 2}
                    ],
                },
            )
            created.raise_for_status()
            job_id = created.json()["id"]

            upload_start = time.perf_counter()
            upload = client.post(
                f"/api/v1/jobs/{job_id}/resume-batches",
                headers=headers,
                files=[
                    ("files", (f"synthetic-{index}.pdf", data, "application/pdf"))
                    for index, data in enumerate(contents)
                ],
            )
            upload.raise_for_status()
            upload_ms = round((time.perf_counter() - upload_start) * 1000, 3)
            task_ids = [item["task_id"] for item in upload.json()["tasks"]]

            processing_samples = []
            for _task in task_ids:
                started = time.perf_counter()
                if not worker.process_one():
                    raise RuntimeError(
                        "Synthetic processing task was unexpectedly unavailable."
                    )
                processing_samples.append(time.perf_counter() - started)

            with tempfile.TemporaryDirectory(
                prefix="resumeai-parser-bench-"
            ) as parse_dir:
                parse_path = Path(parse_dir) / "synthetic.pdf"
                parse_path.write_bytes(contents[0])
                parse_samples = []
                for _ in range(25):
                    started = time.perf_counter()
                    parse_document(parse_path)
                    parse_samples.append(time.perf_counter() - started)

            matching_start = time.perf_counter()
            matching = client.post(
                f"/api/v1/jobs/{job_id}/matching-analyses", headers=headers
            )
            matching.raise_for_status()
            matching_ms = round((time.perf_counter() - matching_start) * 1000, 3)

            resume_id = upload.json()["tasks"][0]["resume_id"]
            download_start = time.perf_counter()
            downloaded = client.get(
                f"/api/v1/resumes/{resume_id}/download", headers=headers
            )
            downloaded.raise_for_status()
            download_ms = round((time.perf_counter() - download_start) * 1000, 3)

            def health_request() -> float:
                started = time.perf_counter()
                response = client.get("/health")
                response.raise_for_status()
                return time.perf_counter() - started

            concurrency_start = time.perf_counter()
            with ThreadPoolExecutor(max_workers=8) as executor:
                concurrent_samples = list(
                    executor.map(
                        lambda _index: health_request(), range(concurrent_requests)
                    )
                )
            concurrency_wall_ms = round(
                (time.perf_counter() - concurrency_start) * 1000, 3
            )
            _, peak_memory = tracemalloc.get_traced_memory()
            return {
                "benchmark": "resumeai-local-synthetic-smoke-v1",
                "scope": "Single-process Windows local smoke benchmark; not a production load or capacity guarantee.",
                "synthetic_resume_count": upload_count,
                "api_concurrent_requests": concurrent_requests,
                "upload_batch_ms": upload_ms,
                "worker_parse_and_persist": _summary(processing_samples),
                "pdf_parser": _summary(parse_samples),
                "matching_run_ms": matching_ms,
                "authorized_file_download_ms": download_ms,
                "concurrent_health_requests": {
                    **_summary(concurrent_samples),
                    "wall_time_ms": concurrency_wall_ms,
                },
                "peak_traced_python_bytes": peak_memory,
                "analysis_count": matching.json()["analyzed_count"],
                "download_bytes": len(downloaded.content),
                "worker_completed": len(task_ids),
                "worker_expected_status": TaskStatus.COMPLETED.value,
            }
    finally:
        tracemalloc.stop()
        routes.SessionLocal = previous["routes.SessionLocal"]
        worker.SessionLocal = previous["worker.SessionLocal"]
        settings.ingestion_api_token = previous["ingestion_api_token"]
        settings.ingestion_user_id = previous["ingestion_user_id"]
        settings.resume_storage_dir = previous["resume_storage_dir"]
        engine.dispose()


def main() -> None:
    print(json.dumps(run(), indent=2))


if __name__ == "__main__":
    main()
