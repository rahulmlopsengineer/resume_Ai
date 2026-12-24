"""Local Companion configuration (strictly bound to localhost)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def default_state_dir() -> Path:
    base = os.getenv("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    return Path(base) / "ResumeAI" / "companion"


@dataclass(frozen=True)
class CompanionConfig:
    host: str = "127.0.0.1"
    port: int = int(os.getenv("COMPANION_PORT", "43110"))
    ollama_base_url: str = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
    state_dir: Path = Path(os.getenv("COMPANION_STATE_DIR", str(default_state_dir())))
    allowed_origins_env: str = os.getenv("COMPANION_ALLOWED_ORIGINS", "")

    @property
    def default_allowed_origins(self) -> set[str]:
        origins = {
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            f"http://127.0.0.1:{self.port}",
            f"http://localhost:{self.port}",
        }
        if self.allowed_origins_env:
            for item in self.allowed_origins_env.split(","):
                cleaned = item.strip().rstrip("/")
                if cleaned:
                    origins.add(cleaned)
        return origins


config = CompanionConfig()
