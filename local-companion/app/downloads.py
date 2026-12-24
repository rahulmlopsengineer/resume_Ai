"""Real streaming Ollama download manager with cancellation and SSE events."""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Iterator
from uuid import uuid4

import httpx

from app.config import config
from app.ollama_client import ollama_snapshot


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class DownloadRecord:
    download_id: str
    model_id: str
    ollama_tag: str
    status: str = "Queued"
    progress_percent: float | None = None
    downloaded_bytes: int | None = None
    total_bytes: int | None = None
    speed_bytes_per_second: float | None = None
    message: str = "Queued for Ollama pull"
    error_message: str | None = None
    started_at: str = field(default_factory=_now_iso)
    updated_at: str = field(default_factory=_now_iso)
    completed_at: str | None = None
    cancel_event: threading.Event = field(default_factory=threading.Event)

    def to_dict(self) -> dict[str, Any]:
        return {
            "download_id": self.download_id,
            "model_id": self.model_id,
            "ollama_tag": self.ollama_tag,
            "status": self.status,
            "progress_percent": self.progress_percent,
            "downloaded_bytes": self.downloaded_bytes,
            "total_bytes": self.total_bytes,
            "speed_bytes_per_second": self.speed_bytes_per_second,
            "message": self.message,
            "error_message": self.error_message,
            "started_at": self.started_at,
            "updated_at": self.updated_at,
            "completed_at": self.completed_at,
        }


class DownloadManager:
    def __init__(
        self,
        *,
        snapshot_fn: Callable[[], dict[str, Any]] = ollama_snapshot,
        stream_pull_fn: Callable[[str, threading.Event], Iterator[dict[str, Any]]] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._downloads: dict[str, DownloadRecord] = {}
        self._cond = threading.Condition(self._lock)
        self._snapshot_fn = snapshot_fn
        self._stream_pull_fn = stream_pull_fn or self._default_stream_pull

    def _default_stream_pull(
        self, tag: str, cancel_event: threading.Event
    ) -> Iterator[dict[str, Any]]:
        url = f"{config.ollama_base_url.rstrip('/')}/api/pull"
        with httpx.Client(timeout=httpx.Timeout(30.0, read=120.0), trust_env=False) as client:
            with client.stream(
                "POST",
                url,
                json={"name": tag, "stream": True},
            ) as response:
                response.raise_for_status()
                for line in response.iter_lines():
                    if cancel_event.is_set():
                        return
                    if line:
                        yield json.loads(line)

    def list_downloads(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = sorted(
                self._downloads.values(),
                key=lambda item: item.started_at,
                reverse=True,
            )
            return [row.to_dict() for row in rows]

    def get_download(self, download_id: str) -> dict[str, Any] | None:
        with self._lock:
            rec = self._downloads.get(download_id)
            return rec.to_dict() if rec else None

    def start_download(self, model_id: str, ollama_tag: str) -> dict[str, Any]:
        with self._lock:
            for existing in self._downloads.values():
                if existing.model_id == model_id and existing.status in {
                    "Queued",
                    "Downloading",
                    "Verifying",
                }:
                    return existing.to_dict()
            rec = DownloadRecord(
                download_id=str(uuid4()),
                model_id=model_id,
                ollama_tag=ollama_tag,
                status="Queued",
            )
            self._downloads[rec.download_id] = rec
            self._cond.notify_all()
        worker = threading.Thread(
            target=self._run_download,
            args=(rec.download_id,),
            daemon=True,
        )
        worker.start()
        return rec.to_dict()

    def cancel_download(self, download_id: str) -> dict[str, Any] | None:
        with self._lock:
            rec = self._downloads.get(download_id)
            if rec is None:
                return None
            if rec.status in {"Installed", "Failed", "Cancelled"}:
                return rec.to_dict()
            rec.cancel_event.set()
            rec.status = "Cancelled"
            rec.message = "Download cancelled by user."
            rec.completed_at = _now_iso()
            rec.updated_at = rec.completed_at
            self._cond.notify_all()
            return rec.to_dict()

    def _run_download(self, download_id: str) -> None:
        with self._lock:
            rec = self._downloads[download_id]
            if rec.cancel_event.is_set():
                return
            rec.status = "Downloading"
            rec.message = "Connected to Ollama pull stream"
            rec.updated_at = _now_iso()
            self._cond.notify_all()

        layer_progress: dict[str, tuple[int, int]] = {}
        prev_bytes = 0
        prev_time = time.monotonic()

        try:
            for update in self._stream_pull_fn(rec.ollama_tag, rec.cancel_event):
                if rec.cancel_event.is_set():
                    with self._lock:
                        rec.status = "Cancelled"
                        rec.message = "Download cancelled by user."
                        rec.completed_at = rec.completed_at or _now_iso()
                        rec.updated_at = _now_iso()
                        self._cond.notify_all()
                    return
                if update.get("error"):
                    raise RuntimeError(str(update["error"])[:240])
                status_text = str(update.get("status") or "Downloading")[:200]
                completed = update.get("completed")
                total = update.get("total")
                now = time.monotonic()
                speed: float | None = None
                agg_completed: int | None = None
                agg_total: int | None = None

                if isinstance(completed, int) and isinstance(total, int) and total > 0:
                    layer = str(update.get("digest") or status_text)
                    old_comp = layer_progress.get(layer, (total, 0))[1]
                    layer_progress[layer] = (total, max(old_comp, completed))
                    agg_total = sum(v[0] for v in layer_progress.values())
                    agg_completed = sum(v[1] for v in layer_progress.values())
                    if now > prev_time:
                        speed = max(0, agg_completed - prev_bytes) / (now - prev_time)
                        prev_bytes = agg_completed
                        prev_time = now

                done = status_text.casefold() == "success"
                if done:
                    with self._lock:
                        rec.status = "Verifying"
                        rec.message = "Verifying installed model in Ollama"
                        rec.updated_at = _now_iso()
                        self._cond.notify_all()
                    verified = self._snapshot_fn()
                    if (
                        verified.get("status") != "healthy"
                        or rec.ollama_tag not in (verified.get("installed") or {})
                    ):
                        raise RuntimeError(
                            "Ollama reported pull completion, but the model was not listed in /api/tags."
                        )
                    with self._lock:
                        rec.status = "Installed"
                        rec.progress_percent = 100.0
                        rec.message = f"Installed {rec.ollama_tag}"
                        rec.completed_at = _now_iso()
                        rec.updated_at = rec.completed_at
                        self._cond.notify_all()
                    return

                with self._lock:
                    if rec.cancel_event.is_set():
                        rec.status = "Cancelled"
                        rec.completed_at = rec.completed_at or _now_iso()
                        rec.updated_at = _now_iso()
                        self._cond.notify_all()
                        return
                    if "verif" in status_text.casefold():
                        rec.status = "Verifying"
                    else:
                        rec.status = "Downloading"
                    if agg_completed is not None and agg_total and agg_total > 0:
                        rec.downloaded_bytes = agg_completed
                        rec.total_bytes = agg_total
                        rec.progress_percent = round(100.0 * agg_completed / agg_total, 2)
                    if speed is not None:
                        rec.speed_bytes_per_second = round(speed, 2)
                    rec.message = status_text
                    rec.updated_at = _now_iso()
                    self._cond.notify_all()

            if rec.cancel_event.is_set():
                return
            raise RuntimeError("Ollama closed the pull stream before reporting completion.")
        except Exception as exc:
            with self._lock:
                if rec.status != "Cancelled":
                    rec.status = "Failed"
                    rec.error_message = str(exc)[:300]
                    rec.message = "Download failed"
                    rec.completed_at = _now_iso()
                    rec.updated_at = rec.completed_at
                    self._cond.notify_all()

    def iter_events(self, download_id: str, timeout_seconds: float = 30.0) -> Iterator[dict[str, Any]]:
        last_sent: str | None = None
        deadline = time.monotonic() + timeout_seconds
        while True:
            with self._lock:
                rec = self._downloads.get(download_id)
                if rec is None:
                    yield {"type": "error", "message": "Download not found."}
                    return
                payload = rec.to_dict()
                serialized = json.dumps(payload, sort_keys=True)
                if serialized != last_sent:
                    last_sent = serialized
                    yield {"type": "progress", "download": payload}
                if rec.status in {"Installed", "Failed", "Cancelled"}:
                    yield {"type": "done", "download": payload}
                    return
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return
                self._cond.wait(timeout=min(1.0, remaining))
