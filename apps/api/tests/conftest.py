"""Shared pytest fixtures: test database, app/client and auth helpers.

The test database comes from ``TEST_DATABASE_URL`` (default: the Compose
Postgres on host port 55432, database ``admitiq_test`` - never port 5432, a
local PostgreSQL owns it). The schema is created once per session and every
test runs in an outer transaction that is rolled back afterwards.
"""

from __future__ import annotations

import os
import time
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import Connection, Engine, make_url
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Environment, Settings
from app.core.rate_limit import InMemoryRateLimiter
from app.db.models import Base, User
from app.db.models.enums import UserRole
from app.db.session import get_db
from app.factory import create_app
from tests.factories import DataFactory, bearer

DEFAULT_TEST_DATABASE_URL = (
    "postgresql+psycopg://admitiq:admitiq-local-dev@localhost:55432/admitiq_test"
)
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", DEFAULT_TEST_DATABASE_URL)
ALLOW_NON_TEST_DATABASE_ENV = "ALLOW_NON_TEST_DATABASE"

TEST_JWT_SECRET = "test-supabase-jwt-secret-0123456789abcdef"
TEST_JWT_AUDIENCE = "authenticated"
TEST_JWT_ISSUER = "https://test-project.supabase.co/auth/v1"


def build_test_settings(**overrides: Any) -> Settings:
    """Settings for tests: HS256 secret, no Supabase URL, issuer pinned."""
    values: dict[str, Any] = {
        "env": Environment.TEST,
        "secret_key": "test-secret-key-not-used-in-production",
        "database_url": TEST_DATABASE_URL,
        "redis_url": "redis://localhost:6379/15",
        "supabase_url": None,
        "supabase_jwt_secret": TEST_JWT_SECRET,
        "supabase_jwt_audience": TEST_JWT_AUDIENCE,
        "supabase_jwt_issuer": TEST_JWT_ISSUER,
        "rate_limit_enabled": True,
        "rate_limit_public_requests": 60,
        "rate_limit_auth_attempts": 10,
        "rate_limit_authenticated_requests": 120,
        "rate_limit_admin_requests": 300,
        "rate_limit_window_seconds": 60,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def mint_test_token(
    *,
    sub: str = "student-sub",
    email: str | None = "student@example.test",
    audience: str = TEST_JWT_AUDIENCE,
    issuer: str | None = TEST_JWT_ISSUER,
    expires_in: int = 3600,
    secret: str = TEST_JWT_SECRET,
    algorithm: str = "HS256",
    extra: dict[str, Any] | None = None,
) -> str:
    """Mint an HS256 token with the same shape as a Supabase access token."""
    now = int(time.time())
    payload: dict[str, Any] = {
        "sub": sub,
        "aud": audience,
        "iat": now,
        "exp": now + expires_in,
    }
    if email is not None:
        payload["email"] = email
    if issuer is not None:
        payload["iss"] = issuer
    if extra:
        payload.update(extra)
    return jwt.encode(payload, secret, algorithm=algorithm)


def require_test_database(url: str, *, allow_unsafe: bool = False) -> str:
    """Refuse to drop/create a schema outside a database whose name ends with ``_test``.

    ``ALLOW_NON_TEST_DATABASE=1`` is the explicit escape hatch for a deliberately
    disposable database with another name.
    """
    database = make_url(url).database or ""
    if database.endswith("_test") or allow_unsafe:
        return database
    raise pytest.UsageError(
        f"Refusing to drop/create the schema in database {database!r}: its name must end "
        f"with '_test'. Set {ALLOW_NON_TEST_DATABASE_ENV}=1 to override."
    )


@pytest.fixture(scope="session")
def test_engine() -> Iterator[Engine]:
    """Create the test schema once per session and drop it at the end."""
    require_test_database(
        TEST_DATABASE_URL, allow_unsafe=os.environ.get(ALLOW_NON_TEST_DATABASE_ENV) == "1"
    )
    engine = create_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield engine
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def db_connection(test_engine: Engine) -> Iterator[Connection]:
    """One connection with an outer transaction rolled back after the test."""
    connection = test_engine.connect()
    transaction = connection.begin()
    try:
        yield connection
    finally:
        transaction.rollback()
        connection.close()


@pytest.fixture
def session_factory(db_connection: Connection) -> sessionmaker[Session]:
    """Session factory that joins the test's outer transaction via savepoints."""
    return sessionmaker(
        bind=db_connection,
        autoflush=False,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )


@pytest.fixture
def db_session(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    """A session bound to the rolled-back test transaction."""
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def settings_factory() -> Callable[..., Settings]:
    """Build settings for tests with per-test overrides."""
    return build_test_settings


@pytest.fixture
def test_settings() -> Settings:
    """Default test settings."""
    return build_test_settings()


@pytest.fixture
def mint_token() -> Callable[..., str]:
    """Mint HS256 test tokens (expired, wrong audience/issuer, custom claims...)."""
    return mint_test_token


@pytest.fixture
def create_user(db_session: Session) -> Callable[..., User]:
    """Insert a user row inside the test transaction."""

    def _create(
        *,
        email: str,
        role: UserRole = UserRole.STUDENT,
        subject: str | None = None,
        display_name: str | None = None,
        is_active: bool = True,
    ) -> User:
        user = User(
            external_subject_id=subject or f"sub-{uuid.uuid4().hex}",
            email=email,
            role=role,
            display_name=display_name or email.split("@", 1)[0],
            is_active=is_active,
        )
        db_session.add(user)
        db_session.flush()
        return user

    return _create


@pytest.fixture
def app_factory(db_session: Session) -> Callable[..., FastAPI]:
    """Build an app with the test DB override and a fresh in-memory limiter."""

    def _factory(**overrides: Any) -> FastAPI:
        application = create_app(
            build_test_settings(**overrides),
            rate_limiter=InMemoryRateLimiter(),
        )

        def override_get_db() -> Iterator[Session]:
            yield db_session

        application.dependency_overrides[get_db] = override_get_db
        return application

    return _factory


@pytest.fixture
def app(app_factory: Callable[..., FastAPI]) -> FastAPI:
    """Default DB-backed app."""
    return app_factory()


@pytest.fixture
def client_factory(app_factory: Callable[..., FastAPI]) -> Callable[..., TestClient]:
    """Build a TestClient for an app with custom settings overrides."""

    def _factory(**overrides: Any) -> TestClient:
        return TestClient(app_factory(**overrides))

    return _factory


@pytest.fixture
def client(client_factory: Callable[..., TestClient]) -> TestClient:
    """Default DB-backed client."""
    return client_factory()


@pytest.fixture
def public_client() -> Iterator[TestClient]:
    """Client for DB-free endpoints (health, pathways) with a fresh limiter.

    Function-scoped on purpose: a shared limiter would carry rate-limit counters
    from one test into the next.
    """
    application = create_app(
        build_test_settings(),
        rate_limiter=InMemoryRateLimiter(),
    )
    with TestClient(application) as test_client:
        yield test_client


@pytest.fixture
def cli_session_factory(db_connection: Connection) -> sessionmaker[Session]:
    """Session factory for exercising the CLI against the test transaction."""
    return sessionmaker(
        bind=db_connection,
        autoflush=False,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )


@pytest.fixture
def factory(db_session: Session) -> DataFactory:
    """Synthetic row builder bound to the test transaction."""
    return DataFactory(db_session)


@pytest.fixture
def admin_headers(
    create_user: Callable[..., User], mint_token: Callable[..., str]
) -> dict[str, str]:
    """Bearer header for an admin account."""
    user = create_user(email="admin@example.test", role=UserRole.ADMIN, subject="admin-sub")
    return bearer(mint_token(sub=user.external_subject_id, email=user.email))


@pytest.fixture
def reviewer_headers(
    create_user: Callable[..., User], mint_token: Callable[..., str]
) -> dict[str, str]:
    """Bearer header for a reviewer account."""
    user = create_user(
        email="reviewer@example.test", role=UserRole.REVIEWER, subject="reviewer-sub"
    )
    return bearer(mint_token(sub=user.external_subject_id, email=user.email))


@pytest.fixture
def student_headers(
    create_user: Callable[..., User], mint_token: Callable[..., str]
) -> dict[str, str]:
    """Bearer header for a student account."""
    user = create_user(email="student@example.test", role=UserRole.STUDENT, subject="student-sub")
    return bearer(mint_token(sub=user.external_subject_id, email=user.email))
