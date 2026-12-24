import pytest


@pytest.fixture(autouse=True)
def _reset_rate_limit_windows():
    from app import main as app_main

    app_main._rate_windows.clear()
    yield
    app_main._rate_windows.clear()
