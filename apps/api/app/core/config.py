"""Application settings loaded from environment variables and ``.env``."""

from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Self

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

MIN_SECRET_KEY_LENGTH = 32
WEAK_SECRET_KEYS = frozenset({"", "change-me"})


class Environment(StrEnum):
    """Deployment environment the API is running in."""

    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class StorageBackend(StrEnum):
    """Where raw source documents are stored."""

    LOCAL = "local"
    SUPABASE = "supabase"


class SearchProvider(StrEnum):
    """Web search adapter used by the research engine."""

    TAVILY = "tavily"
    BRAVE = "brave"


class Settings(BaseSettings):
    """Typed application settings; every field has a safe local default."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    env: Environment = Environment.DEVELOPMENT
    log_level: str = "INFO"

    # PostgreSQL. The postgres_* values configure the compose database
    # service; the API connects through database_url.
    postgres_user: str = "admitiq"
    postgres_password: str = "admitiq-local-dev"
    postgres_db: str = "admitiq"
    database_url: str = "postgresql+psycopg://admitiq:admitiq-local-dev@localhost:5432/admitiq"

    # Redis (jobs and caching)
    redis_url: str = "redis://localhost:6379/0"

    # API
    api_cors_origins: list[str] = ["http://localhost:3000"]
    secret_key: str = "change-me"
    rate_limit_enabled: bool = True
    rate_limit_public_requests: int = 60
    rate_limit_auth_attempts: int = 10
    rate_limit_authenticated_requests: int = 120
    rate_limit_admin_requests: int = 300
    rate_limit_window_seconds: int = 60

    # Supabase (auth, managed Postgres and storage)
    supabase_url: str | None = None
    supabase_anon_key: str | None = None
    supabase_service_role_key: str | None = None
    # HS256 shared secret. Development and test only: production verifies
    # Supabase tokens against the project JWKS instead.
    supabase_jwt_secret: str | None = None
    supabase_jwt_audience: str = "authenticated"
    # Defaults to {supabase_url}/auth/v1 when unset and supabase_url is set.
    supabase_jwt_issuer: str | None = None
    auth_jwks_cache_seconds: int = Field(default=3600, gt=0)

    # Document storage
    storage_backend: StorageBackend = StorageBackend.LOCAL
    local_storage_dir: Path = Path("var/storage")

    # Research engine (search and LLM extraction)
    search_provider: SearchProvider = SearchProvider.TAVILY
    tavily_api_key: str | None = None
    brave_api_key: str | None = None
    llm_provider: str | None = None
    llm_model: str | None = None
    llm_api_key: str | None = None

    @property
    def resolved_jwt_issuer(self) -> str | None:
        """Configured issuer, else the Supabase auth issuer derived from the URL."""
        if self.supabase_jwt_issuer:
            return self.supabase_jwt_issuer.rstrip("/")
        if self.supabase_url:
            return f"{self.supabase_url.rstrip('/')}/auth/v1"
        return None

    @model_validator(mode="after")
    def _reject_weak_production_secret(self) -> Self:
        """Refuse to start in production with a placeholder or short secret."""
        if self.env is Environment.PRODUCTION:
            secret_key = self.secret_key.strip()
            if secret_key in WEAK_SECRET_KEYS or len(secret_key) < MIN_SECRET_KEY_LENGTH:
                raise ValueError(
                    "SECRET_KEY must be a random value of at least "
                    f"{MIN_SECRET_KEY_LENGTH} characters when ENV=production; "
                    "the default 'change-me' is not allowed."
                )
        return self

    @model_validator(mode="after")
    def _reject_hs256_secret_in_production(self) -> Self:
        """Production must verify Supabase tokens with JWKS, never a shared secret."""
        if self.env is Environment.PRODUCTION and self.supabase_jwt_secret:
            raise ValueError(
                "SUPABASE_JWT_SECRET must not be set when ENV=production: "
                "production verifies Supabase tokens against the project JWKS. "
                "Set SUPABASE_URL instead and remove SUPABASE_JWT_SECRET."
            )
        return self


@lru_cache
def get_settings() -> Settings:
    """Return process-wide settings, loaded once."""
    return Settings()
