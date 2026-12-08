"""Application settings loaded from environment variables and ``.env``."""

from enum import StrEnum
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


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
    rate_limit_requests: int = 60
    rate_limit_window_seconds: int = 60

    # Supabase (auth, managed Postgres and storage)
    supabase_url: str | None = None
    supabase_anon_key: str | None = None
    supabase_service_role_key: str | None = None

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


@lru_cache
def get_settings() -> Settings:
    """Return process-wide settings, loaded once."""
    return Settings()
