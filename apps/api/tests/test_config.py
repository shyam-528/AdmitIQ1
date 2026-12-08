"""Settings validation, especially the production secret-key guard."""

import pytest
from pydantic import ValidationError

from app.core.config import Environment, Settings

PRODUCTION_SECRET = "s" * 32


def _clear_ambient_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove environment variables that could leak into an explicit Settings()."""
    for name in ("ENV", "SECRET_KEY"):
        monkeypatch.delenv(name, raising=False)


def test_production_rejects_weak_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_ambient_env(monkeypatch)
    for weak in ("", "change-me", "too-short"):
        with pytest.raises(ValidationError, match="SECRET_KEY"):
            Settings(_env_file=None, env=Environment.PRODUCTION, secret_key=weak)


def test_production_accepts_a_long_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_ambient_env(monkeypatch)
    settings = Settings(_env_file=None, env=Environment.PRODUCTION, secret_key=PRODUCTION_SECRET)
    assert settings.env is Environment.PRODUCTION
    assert settings.secret_key == PRODUCTION_SECRET


def test_development_accepts_the_placeholder_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_ambient_env(monkeypatch)
    settings = Settings(_env_file=None, env=Environment.DEVELOPMENT, secret_key="change-me")
    assert settings.env is Environment.DEVELOPMENT
    assert settings.secret_key == "change-me"
