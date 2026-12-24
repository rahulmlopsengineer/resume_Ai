"""Unified AI model catalog extending existing ResumeAI catalog metadata."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.ai.providers.demo_provider import DEMO_MODEL_ID
from app.ai.providers.groq_provider import GROQ_CURATED_MODELS
from app.services.model_management import CATALOG as LEGACY_CATALOG, GB, get_model_catalog

# Additional verified catalog entries (local Ollama & Groq Cloud) without inventing unverified sizes.
EXTENDED_CATALOG_ENTRIES: dict[str, dict[str, Any]] = {
    "gemma2:2b": {
        "model_id": "gemma2:2b",
        "name": "Gemma 2 2B",
        "provider": "Google via Ollama",
        "provider_id": "ollama",
        "family": "Gemma 2",
        "parameter_count": "2B",
        "quantization": "Reported by Ollama after download",
        "category": "lightweight",
        "version": "gemma2:2b",
        "size_bytes": None,
        "size_source": "Reported by local Ollama after download",
        "purpose": "Compact instruction-following Gemma 2 model for CPU/low-RAM local machines.",
        "architecture": "Gemma 2, 2B parameters",
        "supported_tasks": ["text generation", "instruction following", "JSON filter interpretation"],
        "context_length": 8_192,
        "context_source": "Gemma 2 specification",
        "license": "Gemma Terms of Use",
        "license_url": "https://ai.google.dev/gemma/terms",
        "documentation_url": "https://ollama.com/library/gemma2:2b",
        "install_method": "ollama",
        "ollama_tag": "gemma2:2b",
        "features": ["recruiter_chat", "natural_language_filtering"],
        "minimum_ram_bytes": 4 * GB,
        "recommended_ram_bytes": 8 * GB,
        "minimum_vram_bytes": None,
        "requirements_confidence": "estimate",
        "is_cloud": False,
    },
    "qwen2.5-coder:3b": {
        "model_id": "qwen2.5-coder:3b",
        "name": "Qwen 2.5 Coder 3B",
        "provider": "Qwen via Ollama",
        "provider_id": "ollama",
        "family": "Qwen 2.5 Coder",
        "parameter_count": "3B",
        "quantization": "Reported by Ollama after download",
        "category": "coding",
        "version": "qwen2.5-coder:3b",
        "size_bytes": None,
        "size_source": "Reported by local Ollama after download",
        "purpose": "Local coding and structured JSON assistant model via Ollama.",
        "architecture": "Qwen 2.5 Coder, 3B parameters",
        "supported_tasks": ["coding assistance", "structured JSON"],
        "context_length": 32_768,
        "context_source": "Qwen 2.5 specification",
        "license": "Qwen License",
        "license_url": None,
        "documentation_url": "https://ollama.com/library/qwen2.5-coder:3b",
        "install_method": "ollama",
        "ollama_tag": "qwen2.5-coder:3b",
        "features": ["recruiter_chat"],
        "minimum_ram_bytes": 6 * GB,
        "recommended_ram_bytes": 8 * GB,
        "minimum_vram_bytes": None,
        "requirements_confidence": "estimate",
        "is_cloud": False,
    },
    "llama3.2:1b": {
        "model_id": "llama3.2:1b",
        "name": "Llama 3.2 1B",
        "provider": "Meta via Ollama",
        "provider_id": "ollama",
        "family": "Llama 3.2",
        "parameter_count": "1B",
        "quantization": "Reported by Ollama after download",
        "category": "instruction_following",
        "version": "llama3.2:1b",
        "size_bytes": None,
        "size_source": "Reported by local Ollama after download",
        "purpose": "Lightweight instruction-following local model for fast CPU inference.",
        "architecture": "Llama 3.2, 1B parameters",
        "supported_tasks": ["instruction following", "text generation"],
        "context_length": 128_000,
        "context_source": "Llama 3.2 specification",
        "license": "Llama 3.2 Community License",
        "license_url": None,
        "documentation_url": "https://ollama.com/library/llama3.2:1b",
        "install_method": "ollama",
        "ollama_tag": "llama3.2:1b",
        "features": ["recruiter_chat", "natural_language_filtering"],
        "minimum_ram_bytes": 4 * GB,
        "recommended_ram_bytes": 8 * GB,
        "minimum_vram_bytes": None,
        "requirements_confidence": "estimate",
        "is_cloud": False,
    },
    DEMO_MODEL_ID: {
        "model_id": DEMO_MODEL_ID,
        "name": "ResumeAI Deterministic Demo",
        "provider": "ResumeAI Built-in",
        "provider_id": "demo",
        "family": "Deterministic",
        "parameter_count": None,
        "quantization": None,
        "category": "general_purpose",
        "version": "1.0",
        "size_bytes": None,
        "size_source": "No model weights required",
        "purpose": "Deterministic recruiter workflows, job drafting, and TF-IDF matching without external AI.",
        "architecture": "Rule-based & taxonomy-backed deterministic pipeline",
        "supported_tasks": ["job drafting", "filter parsing", "TF-IDF matching"],
        "context_length": None,
        "context_source": "Not applicable",
        "license": "ResumeAI",
        "license_url": None,
        "documentation_url": None,
        "install_method": "bundled",
        "ollama_tag": None,
        "features": ["recruiter_chat", "natural_language_filtering"],
        "minimum_ram_bytes": None,
        "recommended_ram_bytes": None,
        "minimum_vram_bytes": None,
        "requirements_confidence": "not_applicable",
        "is_cloud": False,
    },
}

for _groq_item in GROQ_CURATED_MODELS:
    _mid = f"groq:{_groq_item['model_id']}"
    EXTENDED_CATALOG_ENTRIES[_mid] = {
        "model_id": _mid,
        "remote_model_id": _groq_item["model_id"],
        "name": _groq_item["name"],
        "provider": "Groq Cloud",
        "provider_id": "groq",
        "family": _groq_item["family"],
        "parameter_count": _groq_item["parameter_count"],
        "quantization": "Hosted cloud inference",
        "category": _groq_item["category"],
        "version": _groq_item["model_id"],
        "size_bytes": None,
        "size_source": "Cloud-hosted on Groq infrastructure (no local download)",
        "purpose": _groq_item["purpose"],
        "architecture": f"{_groq_item['family']} ({_groq_item['parameter_count']})",
        "supported_tasks": ["recruiter chat", "JSON filter interpretation", "job drafting"],
        "context_length": _groq_item["context_length"],
        "context_source": _groq_item["context_source"],
        "license": "Groq Cloud API Terms",
        "license_url": "https://groq.com",
        "documentation_url": "https://console.groq.com/docs/models",
        "install_method": "cloud_api",
        "ollama_tag": None,
        "features": ["recruiter_chat", "natural_language_filtering"],
        "minimum_ram_bytes": None,
        "recommended_ram_bytes": None,
        "minimum_vram_bytes": None,
        "requirements_confidence": "not_applicable",
        "is_cloud": True,
    }


_LEGACY_ENRICHMENT: dict[str, dict[str, Any]] = {
    "gemma3:1b": {
        "provider_id": "ollama",
        "family": "Gemma 3",
        "parameter_count": "1B",
        "category": "lightweight",
        "quantization": "Reported by Ollama after download",
        "is_cloud": False,
    },
    "gemma3:4b": {
        "provider_id": "ollama",
        "family": "Gemma 3",
        "parameter_count": "4B",
        "category": "general_purpose",
        "quantization": "Reported by Ollama after download",
        "is_cloud": False,
    },
    "embeddinggemma": {
        "provider_id": "ollama",
        "family": "EmbeddingGemma",
        "parameter_count": None,
        "category": "embedding_model",
        "quantization": "Reported by Ollama after download",
        "is_cloud": False,
    },
    "resumeai:tfidf-baseline": {
        "provider_id": "bundled",
        "family": "scikit-learn",
        "parameter_count": None,
        "category": "matching",
        "quantization": None,
        "is_cloud": False,
    },
    "liteparse:ocria-nano": {
        "provider_id": "ocr",
        "family": "OCRia",
        "parameter_count": None,
        "category": "ocr",
        "quantization": None,
        "is_cloud": False,
    },
}


def approved_ollama_tags() -> set[str]:
    tags = {
        entry["ollama_tag"]
        for entry in LEGACY_CATALOG.values()
        if entry.get("ollama_tag")
    }
    tags.update(
        entry["ollama_tag"]
        for entry in EXTENDED_CATALOG_ENTRIES.values()
        if entry.get("ollama_tag")
    )
    return tags


def list_unified_catalog(
    session: Session,
    *,
    q: str | None = None,
    provider: str | None = None,
    family: str | None = None,
    category: str | None = None,
    compatibility: str | None = None,
    cloud_deployment: bool = False,
    groq_configured: bool = False,
    groq_active_model: str | None = None,
    active_provider_id: str | None = None,
    active_model_id: str | None = None,
) -> list[dict[str, Any]]:
    """Return enriched unified catalog merging legacy entries and extended Groq/Ollama/Demo entries."""
    legacy_items = get_model_catalog(session)
    items: list[dict[str, Any]] = []
    for item in legacy_items:
        enriched = {**item, **_LEGACY_ENRICHMENT.get(item["model_id"], {})}
        if cloud_deployment and enriched.get("install_method") == "ollama":
            # In cloud deployment, backend cannot probe user's local Ollama directly.
            enriched["installed"] = False
            enriched["installed_size_bytes"] = None
            enriched["ollama_service_status"] = "companion_managed"
            enriched["compatibility_status"] = "insufficient_information"
            enriched["hardware_compatibility"] = "insufficient_information"
            enriched["hardware_reason"] = (
                "Local hardware and Ollama status are reported by the Windows Local Companion."
            )
        enriched["is_active_model"] = (
            active_provider_id == enriched.get("provider_id")
            and active_model_id in {enriched["model_id"], enriched.get("ollama_tag")}
        )
        items.append(enriched)

    for model_id, entry in EXTENDED_CATALOG_ENTRIES.items():
        if model_id in LEGACY_CATALOG:
            continue
        row = dict(entry)
        if row["install_method"] == "cloud_api":
            row["installed"] = groq_configured
            row["downloaded_locally"] = False
            row["installed_size_bytes"] = None
            row["verified"] = True
            row["compatibility_status"] = "compatible"
            row["hardware_compatibility"] = "compatible"
            row["hardware_reason"] = "Runs on Groq Cloud infrastructure; no local RAM/GPU weights required."
            row["disk_compatibility"] = "not_applicable"
            row["disk_reason"] = "Cloud-hosted model."
            row["active_features"] = (
                ["recruiter_chat"]
                if active_provider_id == "groq"
                and groq_active_model == row.get("remote_model_id")
                else []
            )
            row["is_active_model"] = (
                active_provider_id == "groq"
                and active_model_id in {model_id, row.get("remote_model_id")}
            )
        elif row["install_method"] == "bundled":
            row["installed"] = True
            row["downloaded_locally"] = False
            row["installed_size_bytes"] = None
            row["verified"] = True
            row["compatibility_status"] = "compatible"
            row["hardware_compatibility"] = "compatible"
            row["hardware_reason"] = "Runs deterministically without external AI dependencies."
            row["disk_compatibility"] = "not_applicable"
            row["disk_reason"] = "No separate weights."
            row["active_features"] = (
                ["recruiter_chat"] if active_provider_id == "demo" else []
            )
            row["is_active_model"] = active_provider_id == "demo"
        else:
            row["installed"] = False
            row["downloaded_locally"] = False
            row["installed_size_bytes"] = None
            row["verified"] = False
            row["compatibility_status"] = (
                "insufficient_information" if cloud_deployment else "unknown"
            )
            row["hardware_compatibility"] = row["compatibility_status"]
            row["hardware_reason"] = (
                "Local hardware and Ollama status are reported by the Windows Local Companion."
                if cloud_deployment
                else "Hardware compatibility depends on local system resources and Ollama."
            )
            row["disk_compatibility"] = "unknown"
            row["disk_reason"] = "Download size is reported by Ollama during manifest resolution."
            row["active_features"] = []
            row["is_active_model"] = (
                active_provider_id == "ollama"
                and active_model_id in {model_id, row.get("ollama_tag")}
            )
        items.append(row)

    filtered = items
    if q:
        needle = q.strip().casefold()
        filtered = [
            item
            for item in filtered
            if needle
            in " ".join(
                str(x or "")
                for x in (
                    item.get("model_id"),
                    item.get("name"),
                    item.get("provider"),
                    item.get("family"),
                    item.get("purpose"),
                    item.get("category"),
                )
            ).casefold()
        ]
    if provider and provider != "all":
        filtered = [
            item for item in filtered if item.get("provider_id") == provider.strip().casefold()
        ]
    if family and family != "all":
        filtered = [
            item
            for item in filtered
            if str(item.get("family") or "").casefold() == family.strip().casefold()
        ]
    if category and category != "all":
        filtered = [
            item
            for item in filtered
            if str(item.get("category") or "").casefold() == category.strip().casefold()
        ]
    if compatibility and compatibility != "all":
        compat_norm = compatibility.strip().casefold()
        filtered = [
            item
            for item in filtered
            if str(item.get("compatibility_status") or "").casefold() == compat_norm
        ]
    return filtered


def get_unified_model_detail(
    session: Session,
    model_id: str,
    *,
    cloud_deployment: bool = False,
    groq_configured: bool = False,
    groq_active_model: str | None = None,
    active_provider_id: str | None = None,
    active_model_id: str | None = None,
) -> dict[str, Any] | None:
    items = list_unified_catalog(
        session,
        cloud_deployment=cloud_deployment,
        groq_configured=groq_configured,
        groq_active_model=groq_active_model,
        active_provider_id=active_provider_id,
        active_model_id=active_model_id,
    )
    for item in items:
        if item["model_id"] == model_id or item.get("remote_model_id") == model_id:
            return item
    return None
