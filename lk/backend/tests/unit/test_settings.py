import pytest
from app.application.accounts import acceptable, normalize
from app.core.settings import Settings
from pydantic import ValidationError


def test_credentials() -> None:
    assert normalize(" Ｔest  ") == "test"
    assert not acceptable("short")


def test_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://localhost/test")
    monkeypatch.setenv("REDIS_URL", "redis://localhost")
    monkeypatch.setenv("PUBLIC_ORIGIN", "https://localhost")
    for key in ["ROUTER_TOKEN", "PAYLOAD_HMAC_KEY", "CURSOR_KEY"]:
        monkeypatch.setenv(key, "a" * 32)
    monkeypatch.setenv("ROUTER_BASE_URL", "https://router")
    monkeypatch.setenv("DEMO", "true")
    monkeypatch.setenv("UVICORN_LIMIT_CONCURRENCY", "1")
    with pytest.raises(ValidationError, match="uvicorn_limit_concurrency"):
        Settings()
    monkeypatch.setenv("UVICORN_LIMIT_CONCURRENCY", "48")
    settings = Settings()
    assert settings.demo == "true"
    assert settings.uvicorn_limit_concurrency == 48
    monkeypatch.setenv("DEMO", "yes")
    with pytest.raises(ValidationError):
        Settings()


def test_external_connections_require_tls(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.settings import EventSettings, RouterSettings

    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://localhost/test")
    monkeypatch.setenv("ROUTER_TOKEN", "x" * 32)
    monkeypatch.setenv("ROUTER_BASE_URL", "http://router.invalid")
    monkeypatch.setenv("EVENTS_REDIS_URL", "redis://stream.invalid:6380")
    with pytest.raises(ValidationError):
        EventSettings()
    with pytest.raises(ValidationError):
        RouterSettings()
    monkeypatch.setenv("ROUTER_BASE_URL", "https://router.invalid")
    monkeypatch.setenv("EVENTS_REDIS_URL", "rediss://stream.invalid:6380")
    assert EventSettings().events_redis_url.scheme == "rediss"
    assert RouterSettings().router_base_url == "https://router.invalid"
