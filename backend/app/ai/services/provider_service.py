"""Database-backed AI provider configuration, credential protection, and switching."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.providers.base import AIProvider, AIProviderError, ProviderHealth
from app.ai.providers.demo_provider import DEMO_MODEL_ID, DemoProvider
from app.ai.providers.groq_provider import GROQ_CURATED_MODELS, GroqProvider
from app.ai.providers.ollama_provider import OllamaProvider
from app.ai.security import decrypt_secret, encrypt_secret, mask_api_key, sanitize_error_message
from app.core.config import settings
from app.models.entities import AIProviderConfig, AuditEvent, ModelFeatureSetting
from app.services.model_management import CATALOG as LEGACY_CATALOG

SUPPORTED_PROVIDERS = ("groq", "ollama", "demo")


def _validate_groq_base_url(base_url: str | None) -> str:
    url = (base_url or settings.groq_base_url or "https://api.groq.com/openai/v1").strip().rstrip("/")
    parsed = urlsplit(url)
    private_hosts = {"localhost", "127.0.0.1", "::1"}
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or any(ch in url for ch in "\r\n")
    ):
        raise AIProviderError(
            "INVALID_GROQ_URL",
            "Groq base URL must be a valid HTTP(S) URL without embedded credentials.",
            status_code=422,
            provider_id="groq",
        )
    if parsed.scheme != "https" and parsed.hostname not in private_hosts:
        raise AIProviderError(
            "INSECURE_GROQ_URL",
            "Remote Groq endpoints must use HTTPS.",
            status_code=422,
            provider_id="groq",
        )
    return url


def _env_groq_api_key() -> str:
    if settings.groq_api_key:
        return settings.groq_api_key.strip()
    if settings.llm_api_key and "groq" in (settings.llm_base_url or "").casefold():
        return settings.llm_api_key.strip()
    return ""


def _get_or_init_configs(session: Session, user_id: UUID) -> dict[str, AIProviderConfig]:
    rows = session.scalars(
        select(AIProviderConfig).where(AIProviderConfig.user_id == user_id)
    ).all()
    return {row.provider_id: row for row in rows}


def _resolve_groq_credentials(config: AIProviderConfig | None) -> tuple[str, str | None, str]:
    api_key = ""
    hint: str | None = None
    if config and config.encrypted_api_key:
        try:
            decrypted = decrypt_secret(config.encrypted_api_key)
            if decrypted:
                api_key = decrypted
                hint = config.api_key_hint or mask_api_key(decrypted)
        except ValueError:
            api_key = ""
            hint = None
    if not api_key:
        env_key = _env_groq_api_key()
        if env_key:
            api_key = env_key
            hint = mask_api_key(env_key)
    base_url = (
        (config.base_url if config and config.base_url else None)
        or settings.groq_base_url
        or "https://api.groq.com/openai/v1"
    )
    return api_key, hint, base_url


def resolve_active_provider_state(session: Session, user_id: UUID) -> tuple[str, str]:
    """Determine the currently active (provider_id, model_id) without silent cross-provider fallback."""
    configs = _get_or_init_configs(session, user_id)
    for pid in SUPPORTED_PROVIDERS:
        cfg = configs.get(pid)
        if cfg and cfg.is_active:
            if pid == "groq":
                return "groq", cfg.selected_model or settings.groq_default_model
            if pid == "ollama":
                return "ollama", cfg.selected_model or ""
            return "demo", cfg.selected_model or DEMO_MODEL_ID

    # Backwards-compatible defaults for existing ResumeAI installations
    legacy_chat = session.get(ModelFeatureSetting, "recruiter_chat")
    if legacy_chat and legacy_chat.enabled and legacy_chat.model_id:
        return "ollama", legacy_chat.model_id
    if _env_groq_api_key():
        return "groq", settings.groq_default_model
    return "demo", DEMO_MODEL_ID


def build_provider(
    session: Session,
    user_id: UUID,
    provider_id: str | None = None,
    *,
    model_override: str | None = None,
) -> tuple[AIProvider, dict[str, Any]]:
    """Instantiate the requested or active AIProvider with persisted user config."""
    configs = _get_or_init_configs(session, user_id)
    active_pid, active_model = resolve_active_provider_state(session, user_id)
    target_pid = provider_id or active_pid
    if target_pid not in SUPPORTED_PROVIDERS:
        raise AIProviderError(
            "UNSUPPORTED_PROVIDER",
            f"Unsupported AI provider '{target_pid}'.",
            status_code=422,
            provider_id=str(target_pid),
        )
    cfg = configs.get(target_pid)
    if target_pid == "groq":
        api_key, hint, base_url = _resolve_groq_credentials(cfg)
        selected_model = (
            model_override
            or (cfg.selected_model if cfg else None)
            or (active_model if active_pid == "groq" else None)
            or settings.groq_default_model
        )
        if selected_model.startswith("groq:"):
            selected_model = selected_model[len("groq:") :]
        timeout = int((cfg.preferences or {}).get("timeout_seconds", 30)) if cfg else 30
        provider = GroqProvider(
            api_key=api_key,
            base_url=base_url,
            selected_model=selected_model,
            timeout_seconds=timeout,
        )
        return provider, {
            "provider_id": "groq",
            "selected_model": selected_model,
            "api_key_configured": bool(api_key),
            "api_key_masked": hint,
            "base_url": base_url,
            "is_active": active_pid == "groq",
            "config": cfg,
        }
    if target_pid == "ollama":
        selected_model = (
            model_override
            or (cfg.selected_model if cfg and cfg.selected_model else None)
            or (active_model if active_pid == "ollama" else None)
        )
        if selected_model and selected_model in LEGACY_CATALOG and LEGACY_CATALOG[selected_model].get("ollama_tag"):
            selected_model = LEGACY_CATALOG[selected_model]["ollama_tag"]
        provider = OllamaProvider(
            base_url=settings.ollama_base_url,
            selected_model=selected_model,
            deployment_mode=settings.deployment_mode,
        )
        return provider, {
            "provider_id": "ollama",
            "selected_model": selected_model,
            "base_url": settings.ollama_base_url,
            "is_active": active_pid == "ollama",
            "config": cfg,
        }
    provider = DemoProvider()
    return provider, {
        "provider_id": "demo",
        "selected_model": DEMO_MODEL_ID,
        "is_active": active_pid == "demo",
        "config": cfg,
    }


def _health_to_dict(
    health: ProviderHealth, meta: dict[str, Any], cfg: AIProviderConfig | None
) -> dict[str, Any]:
    return {
        "provider_id": health.provider_id,
        "display_name": health.display_name,
        "status": health.status,
        "configured": health.configured,
        "is_active": bool(meta.get("is_active")),
        "is_cloud": health.is_cloud,
        "selected_model": meta.get("selected_model") or health.selected_model,
        "available_models": health.available_models,
        "message": health.message,
        "error_code": health.error_code,
        "actionable_hint": health.actionable_hint,
        "api_key_configured": meta.get("api_key_configured", False),
        "api_key_masked": meta.get("api_key_masked"),
        "base_url": meta.get("base_url"),
        "preferences": dict(cfg.preferences or {}) if cfg else {},
        "last_tested_at": cfg.last_tested_at.isoformat() if cfg and cfg.last_tested_at else None,
        "last_test_status": cfg.last_test_status if cfg else None,
        "last_test_error": cfg.last_test_error if cfg else None,
        "extra": health.extra,
    }


def list_providers_status(session: Session, user_id: UUID) -> dict[str, Any]:
    active_pid, active_model = resolve_active_provider_state(session, user_id)
    providers = []
    for pid in SUPPORTED_PROVIDERS:
        provider, meta = build_provider(session, user_id, pid)
        if pid == "groq" and not meta.get("api_key_configured"):
            health = provider.health_check()
        elif pid == "groq":
            # Do not make unrequested external network calls on status list unless tested,
            # report configured state cleanly and use cached test status when present.
            cfg: AIProviderConfig | None = meta.get("config")
            status = (
                "connected"
                if cfg and cfg.last_test_status == "passed"
                else "error"
                if cfg and cfg.last_test_status == "failed"
                else "configured"
            )
            health = ProviderHealth(
                provider_id="groq",
                display_name="Groq Cloud",
                status=status,
                configured=True,
                is_cloud=True,
                selected_model=meta.get("selected_model"),
                available_models=[m["model_id"] for m in GROQ_CURATED_MODELS],
                message=(
                    "Groq API key saved. Run Test connection to verify live access."
                    if status == "configured"
                    else (cfg.last_test_error or "Last Groq connectivity check failed.")
                    if status == "error"
                    else "Groq Cloud verified and ready."
                ),
                error_code="GROQ_TEST_FAILED" if status == "error" else None,
            )
        else:
            health = provider.health_check()
        providers.append(_health_to_dict(health, meta, meta.get("config")))
    return {
        "active_provider": active_pid,
        "active_model": active_model,
        "deployment_mode": settings.deployment_mode,
        "providers": providers,
    }


def get_active_provider_summary(session: Session, user_id: UUID) -> dict[str, Any]:
    active_pid, active_model = resolve_active_provider_state(session, user_id)
    provider, meta = build_provider(session, user_id, active_pid)
    label_map = {
        "groq": "Groq Cloud",
        "ollama": "Local Ollama",
        "demo": "Demo Mode",
    }
    return {
        "provider_id": active_pid,
        "provider_label": label_map.get(active_pid, provider.display_name),
        "model_id": active_model or meta.get("selected_model"),
        "is_cloud": provider.is_cloud,
        "configured": True if active_pid == "demo" else bool(
            meta.get("api_key_configured") if active_pid == "groq" else (active_model or meta.get("selected_model"))
        ),
        "deployment_mode": settings.deployment_mode,
    }


def save_groq_config(
    session: Session,
    user_id: UUID,
    *,
    api_key: str | None = None,
    selected_model: str | None = None,
    base_url: str | None = None,
    timeout_seconds: int | None = None,
) -> dict[str, Any]:
    validated_url = _validate_groq_base_url(base_url) if base_url is not None else None
    configs = _get_or_init_configs(session, user_id)
    cfg = configs.get("groq")
    if cfg is None:
        cfg = AIProviderConfig(
            user_id=user_id,
            provider_id="groq",
            is_active=False,
            selected_model=settings.groq_default_model,
            preferences={},
        )
        session.add(cfg)
    if api_key is not None:
        cleaned_key = api_key.strip()
        cfg.encrypted_api_key = encrypt_secret(cleaned_key)
        cfg.api_key_hint = mask_api_key(cleaned_key)
        cfg.last_test_status = None
        cfg.last_test_error = None
    if selected_model is not None:
        model_val = selected_model.strip()
        if model_val.startswith("groq:"):
            model_val = model_val[len("groq:") :]
        cfg.selected_model = model_val
    if validated_url is not None:
        cfg.base_url = validated_url
    if timeout_seconds is not None:
        prefs = dict(cfg.preferences or {})
        prefs["timeout_seconds"] = timeout_seconds
        cfg.preferences = prefs
    cfg.updated_at = datetime.now(timezone.utc)
    session.add(
        AuditEvent(
            actor_id=user_id,
            action="ai_provider_groq_configured",
            details={
                "selected_model": cfg.selected_model,
                "api_key_updated": api_key is not None,
            },
        )
    )
    session.commit()
    session.refresh(cfg)
    _, meta = build_provider(session, user_id, "groq")
    return {
        "provider_id": "groq",
        "configured": bool(meta.get("api_key_configured")),
        "api_key_configured": bool(meta.get("api_key_configured")),
        "api_key_masked": meta.get("api_key_masked"),
        "selected_model": cfg.selected_model,
        "base_url": cfg.base_url or settings.groq_base_url,
        "preferences": cfg.preferences,
        "updated_at": cfg.updated_at.isoformat(),
    }


def delete_groq_config(session: Session, user_id: UUID) -> dict[str, Any]:
    configs = _get_or_init_configs(session, user_id)
    cfg = configs.get("groq")
    was_active = bool(cfg and cfg.is_active)
    if cfg is not None:
        session.delete(cfg)
    if was_active:
        demo_cfg = configs.get("demo")
        if demo_cfg is None:
            demo_cfg = AIProviderConfig(
                user_id=user_id,
                provider_id="demo",
                is_active=True,
                selected_model=DEMO_MODEL_ID,
                preferences={},
            )
            session.add(demo_cfg)
        else:
            demo_cfg.is_active = True
    session.add(
        AuditEvent(
            actor_id=user_id,
            action="ai_provider_groq_removed",
            details={"switched_to_demo": was_active},
        )
    )
    session.commit()
    return {"provider_id": "groq", "removed": True, "active_provider": "demo" if was_active else None}


def test_groq_connection(
    session: Session,
    user_id: UUID,
    *,
    api_key: str | None = None,
    selected_model: str | None = None,
    base_url: str | None = None,
    provider_cls=GroqProvider,
) -> dict[str, Any]:
    configs = _get_or_init_configs(session, user_id)
    cfg = configs.get("groq")
    stored_key, _, stored_url = _resolve_groq_credentials(cfg)
    effective_key = api_key.strip() if api_key else stored_key
    effective_url = _validate_groq_base_url(base_url) if base_url else stored_url
    effective_model = selected_model or (cfg.selected_model if cfg else None) or settings.groq_default_model
    if effective_model.startswith("groq:"):
        effective_model = effective_model[len("groq:") :]
    provider = provider_cls(
        api_key=effective_key,
        base_url=effective_url,
        selected_model=effective_model,
    )
    health = provider.health_check()
    now = datetime.now(timezone.utc)
    if cfg is not None and not api_key:
        cfg.last_tested_at = now
        cfg.last_test_status = "passed" if health.status == "connected" else "failed"
        cfg.last_test_error = None if health.status == "connected" else sanitize_error_message(health.message)
        session.commit()
    return {
        "provider_id": "groq",
        "connected": health.status == "connected",
        "status": health.status,
        "selected_model": effective_model,
        "available_models": health.available_models,
        "message": health.message,
        "error_code": health.error_code,
        "actionable_hint": health.actionable_hint,
        "checked_at": now.isoformat(),
    }


def activate_provider(
    session: Session,
    user_id: UUID,
    *,
    provider_id: str,
    model_id: str | None = None,
    verify_availability: bool = True,
    companion_verified: bool = False,
) -> dict[str, Any]:
    if provider_id not in SUPPORTED_PROVIDERS:
        raise AIProviderError(
            "UNSUPPORTED_PROVIDER",
            f"Unsupported provider '{provider_id}'.",
            status_code=422,
            provider_id=provider_id,
        )

    configs = _get_or_init_configs(session, user_id)
    chosen_model = (model_id or "").strip()

    if provider_id == "groq":
        provider, meta = build_provider(session, user_id, "groq", model_override=chosen_model or None)
        if not meta.get("api_key_configured"):
            raise AIProviderError(
                "GROQ_NOT_CONFIGURED",
                "Configure and save a Groq API key before activating Groq Cloud.",
                status_code=409,
                provider_id="groq",
                actionable_hint="Enter your Groq API key in Provider Settings.",
            )
        chosen_model = str(meta.get("selected_model") or settings.groq_default_model)
        if verify_availability:
            health = provider.health_check()
            if health.status != "connected":
                raise AIProviderError(
                    health.error_code or "GROQ_UNAVAILABLE",
                    health.message,
                    status_code=401 if health.error_code == "GROQ_INVALID_API_KEY" else 502,
                    provider_id="groq",
                    actionable_hint=health.actionable_hint,
                )
    elif provider_id == "ollama":
        if not chosen_model:
            existing_ollama = configs.get("ollama")
            chosen_model = existing_ollama.selected_model if existing_ollama and existing_ollama.selected_model else ""
        if not chosen_model:
            raise AIProviderError(
                "MODEL_REQUIRED",
                "Select an installed local Ollama model before activating Local Gemma.",
                status_code=422,
                provider_id="ollama",
                actionable_hint="Choose an installed model in Installed Models or Model Library.",
            )
        if settings.deployment_mode == "cloud":
            if verify_availability and not companion_verified:
                raise AIProviderError(
                    "LOCAL_COMPANION_REQUIRED",
                    "Local Ollama must be verified through the Windows Local Companion before activating in cloud mode.",
                    status_code=409,
                    provider_id="ollama",
                    actionable_hint="Connect and pair the ResumeAI Local Companion on your machine.",
                )
        elif verify_availability and not companion_verified:
            provider, _ = build_provider(session, user_id, "ollama", model_override=chosen_model)
            health = provider.health_check()
            if health.status != "connected":
                raise AIProviderError(
                    health.error_code or "OLLAMA_UNAVAILABLE",
                    health.message,
                    status_code=503 if health.error_code != "MODEL_NOT_INSTALLED" else 409,
                    provider_id="ollama",
                    actionable_hint=health.actionable_hint,
                )
    else:
        chosen_model = DEMO_MODEL_ID

    for pid in SUPPORTED_PROVIDERS:
        row = configs.get(pid)
        if row is None and pid == provider_id:
            row = AIProviderConfig(
                user_id=user_id,
                provider_id=pid,
                is_active=True,
                selected_model=chosen_model,
                preferences={},
            )
            session.add(row)
        elif row is not None:
            row.is_active = pid == provider_id
            if pid == provider_id:
                row.selected_model = chosen_model
            row.updated_at = datetime.now(timezone.utc)

    # Keep legacy ModelFeatureSetting aligned for recruiter_chat without overwriting other feature bindings
    legacy_setting = session.get(ModelFeatureSetting, "recruiter_chat")
    if provider_id == "ollama" and chosen_model in LEGACY_CATALOG:
        if legacy_setting is None:
            legacy_setting = ModelFeatureSetting(
                feature="recruiter_chat",
                model_id=chosen_model,
                enabled=True,
                configuration={},
            )
            session.add(legacy_setting)
        else:
            legacy_setting.model_id = chosen_model
            legacy_setting.enabled = True
    elif legacy_setting is not None and provider_id != "ollama":
        legacy_setting.enabled = False

    session.add(
        AuditEvent(
            actor_id=user_id,
            action="ai_provider_activated",
            details={"provider_id": provider_id, "model_id": chosen_model},
        )
    )
    session.commit()
    return get_active_provider_summary(session, user_id)
