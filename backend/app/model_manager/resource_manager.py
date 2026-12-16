"""Thread-safe, process-local admission control for local model requests."""

from __future__ import annotations
import threading
import time
from contextlib import contextmanager
from typing import Iterator


class ResourceBusy(RuntimeError):
    pass


class ModelScheduler:
    def __init__(self):
        self._lock = threading.RLock()
        self._lifecycle_lock = threading.Lock()
        self._active = {}
        self._last_duration_ms = None
        self._last_model = None
        self._last_finished_at = None
        self._loaded_model = None
        self._loaded_since = None

    @contextmanager
    def request(self, model: str, maximum: int = 1) -> Iterator[None]:
        with self._lifecycle_lock:
            with self._lock:
                active = self._active.get(model, 0)
                if active >= max(1, min(maximum, 4)):
                    raise ResourceBusy(
                        "The configured local model is at its concurrent request limit. Retry when the active request finishes."
                    )
                if self._loaded_model not in (None, model):
                    raise ResourceBusy(
                        "Another model is marked as loaded. Unload it before switching to avoid simultaneous model memory use."
                    )
                self._active[model] = active + 1
                self._loaded_model = model
                self._loaded_since = self._loaded_since or time.time()
        started = time.perf_counter()
        try:
            yield
        finally:
            with self._lock:
                self._active[model] = max(0, self._active.get(model, 1) - 1)
                self._last_duration_ms = (time.perf_counter() - started) * 1000
                self._last_model = model
                self._last_finished_at = time.time()
                if self._active[model] == 0:
                    self._active.pop(model, None)

    def assert_idle(self, model):
        with self._lock:
            if self._active.get(model, 0):
                raise ResourceBusy(
                    "This model has active requests and cannot be unloaded yet."
                )

    @contextmanager
    def lifecycle(self, model):
        with self._lifecycle_lock:
            self.assert_idle(model)
            yield

    def mark_loaded(self, model):
        with self._lock:
            if model != self._loaded_model:
                self._loaded_model = model
                self._loaded_since = time.time() if model else None

    def snapshot(self):
        with self._lock:
            return {
                "active_requests": sum(self._active.values()),
                "active_requests_by_model": dict(self._active),
                "loaded_model": self._loaded_model,
                "loaded_since": self._loaded_since,
                "last_inference_model": self._last_model,
                "last_inference_duration_ms": self._last_duration_ms,
                "last_inference_finished_at": self._last_finished_at,
            }


scheduler = ModelScheduler()
