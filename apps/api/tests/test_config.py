"""Settings validation, especially the production secret-key and auth guards."""

import pytest
from pydantic import ValidationError

from app.core.config import Environment, Settings

PRODUCTION_SECRET = "s" * 32


def _clear_ambient_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove environment variables that could leak into an explicit Settings()."""
    for name in (
        "ENV",
        "SECRET_KEY",
        "SUPABASE_URL",
        "SUPABASE_ANON_KEY",
        "SUPABASE_SERVICE_ROLE_KEY",
        "SUPABASE_JWT_SECRET",
        "SUPABASE_JWT_AUDIENCE",
        "SUPABASE_JWT_ISSUER",
        "AUTH_JWKS_CACHE_SECONDS",
    ):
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


def test_production_rejects_an_hs256_jwt_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_ambient_env(monkeypatch)
    with pytest.raises(ValidationError, match="SUPABASE_JWT_SECRET"):
        Settings(
            _env_file=None,
            env=Environment.PRODUCTION,
            secret_key=PRODUCTION_SECRET,
            supabase_jwt_secret="shared-secret",
        )


def test_development_accepts_an_hs256_jwt_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_ambient_env(monkeypatch)
    settings = Settings(
        _env_file=None,
        env=Environment.DEVELOPMENT,
        supabase_jwt_secret="shared-secret",
    )
    assert settings.supabase_jwt_secret == "shared-secret"


def test_jwt_issuer_is_derived_from_supabase_url(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_ambient_env(monkeypatch)
    settings = Settings(
        _env_file=None,
        supabase_url="https://project.supabase.co/",
        supabase_jwt_issuer=None,
    )
    assert settings.resolved_jwt_issuer == "https://project.supabase.co/auth/v1"


def test_explicit_jwt_issuer_wins_over_derivation(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_ambient_env(monkeypatch)
    settings = Settings(
        _env_file=None,
        supabase_url="https://project.supabase.co",
        supabase_jwt_issuer="https://issuer.example/auth/v1/",
    )
    assert settings.resolved_jwt_issuer == "https://issuer.example/auth/v1"


def test_no_issuer_without_url_or_explicit_value(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_ambient_env(monkeypatch)
    assert Settings(_env_file=None).resolved_jwt_issuer is None


def test_jwks_cache_seconds_must_be_positive(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_ambient_env(monkeypatch)
    with pytest.raises(ValidationError, match="auth_jwks_cache_seconds"):
        Settings(_env_file=None, auth_jwks_cache_seconds=0)
    assert Settings(_env_file=None, auth_jwks_cache_seconds=1).auth_jwks_cache_seconds == 1


def test_rate_limit_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_ambient_env(monkeypatch)
    settings = Settings(_env_file=None)
    assert settings.rate_limit_enabled is True
    assert settings.rate_limit_public_requests == 60
    assert settings.rate_limit_auth_attempts == 10
    assert settings.rate_limit_authenticated_requests == 120
    assert settings.rate_limit_admin_requests == 300
    assert settings.rate_limit_window_seconds == 60
    assert "rate_limit_requests" not in Settings.model_fields
