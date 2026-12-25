import pytest


@pytest.fixture(autouse=True)
def _isolate_storage_settings_for_tests(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "storage_provider", "local")
    monkeypatch.setattr(settings, "storage_bucket", "")
    monkeypatch.setattr(settings, "storage_region", "")
    monkeypatch.setattr(settings, "storage_endpoint_url", "")
    monkeypatch.setattr(settings, "storage_access_key", "")
    monkeypatch.setattr(settings, "storage_secret_key", "")


@pytest.fixture(autouse=True)
def _reset_rate_limit_windows():
    from app import main as app_main

    app_main._rate_windows.clear()
    yield
    app_main._rate_windows.clear()
