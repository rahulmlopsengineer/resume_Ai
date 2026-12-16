"""Provider adapter interface; providers own local install lifecycle semantics."""

from typing import Any, Protocol
from uuid import UUID

from app.services.model_management import (
    CATALOG,
    ollama_snapshot,
    pull_model_task,
    remove_ollama_model,
)


class ModelProvider(Protocol):
    provider_id: str

    def inventory(self) -> dict[str, Any]: ...
    def install(self, task_id: UUID, model_id: str) -> None: ...
    def remove(self, model_id: str) -> None: ...


class OllamaProvider:
    provider_id = "ollama"

    def __init__(
        self,
        inventory_fn=ollama_snapshot,
        install_fn=pull_model_task,
        remove_fn=remove_ollama_model,
    ):
        self._inventory = inventory_fn
        self._install = install_fn
        self._remove = remove_fn

    def inventory(self) -> dict[str, Any]:
        return self._inventory()

    def install(self, task_id: UUID, model_id: str) -> None:
        self._install(task_id, model_id)

    def remove(self, model_id: str) -> None:
        self._remove(model_id)


def model_provider(
    model_id: str,
    *,
    inventory_fn=ollama_snapshot,
    install_fn=pull_model_task,
    remove_fn=remove_ollama_model,
) -> ModelProvider:
    model = CATALOG.get(model_id)
    if model is None:
        raise ValueError("Unknown model ID")
    if model.get("install_method") == "ollama":
        return OllamaProvider(inventory_fn, install_fn, remove_fn)
    raise ValueError(
        "This catalog model does not have an installable local provider adapter"
    )
