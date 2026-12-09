"""Token verification and authentication/authorisation dependencies."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Annotated, Any

import jwt as pyjwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import security
from app.core.problems import ProblemError
from app.core.security import (
    ASYMMETRIC_ALGORITHMS,
    JwtTokenVerifier,
    TokenClaims,
    TokenVerifierUnavailable,
    build_token_verifier,
    require_roles,
)
from app.db.models import User
from app.db.models.enums import UserRole

AUDIENCE = "authenticated"
ISSUER = "https://issuer.example/auth/v1"


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _hs256_verifier() -> JwtTokenVerifier:
    return JwtTokenVerifier(
        key_resolver=lambda _token: "unit-test-secret-0123456789abcdef",
        algorithms=("HS256",),
        audience=AUDIENCE,
        issuer=ISSUER,
    )


def _hs256_token(**overrides: Any) -> str:
    now = int(time.time())
    payload: dict[str, Any] = {
        "sub": "unit-sub",
        "aud": AUDIENCE,
        "iss": ISSUER,
        "exp": now + 60,
    }
    payload.update(overrides)
    return pyjwt.encode(payload, "unit-test-secret-0123456789abcdef", algorithm="HS256")


def test_hs256_verifier_returns_claims() -> None:
    claims = _hs256_verifier().verify(_hs256_token(email="unit@example.test"))
    assert isinstance(claims, TokenClaims)
    assert claims.sub == "unit-sub"
    assert claims.email == "unit@example.test"


@pytest.mark.parametrize(
    "token",
    [
        pytest.param(_hs256_token(exp=int(time.time()) - 10), id="expired"),
        pytest.param(_hs256_token(aud="other-audience"), id="wrong-audience"),
        pytest.param(_hs256_token(iss="https://evil.example/auth/v1"), id="wrong-issuer"),
        pytest.param(
            pyjwt.encode(
                {"sub": "x", "aud": AUDIENCE, "iss": ISSUER, "exp": int(time.time()) + 60},
                "other-secret-0123456789abcdefghij",
                algorithm="HS256",
            ),
            id="wrong-secret",
        ),
        pytest.param(
            pyjwt.encode(
                {"sub": "x", "aud": AUDIENCE, "iss": ISSUER, "exp": int(time.time()) + 60},
                "",
                algorithm="none",
            ),
            id="alg-none",
        ),
        pytest.param(_hs256_token(exp=None), id="missing-exp"),
        pytest.param(_hs256_token(sub=None), id="missing-sub"),
        pytest.param("not-a-jwt", id="malformed"),
    ],
)
def test_hs256_verifier_rejects_invalid_tokens(token: str) -> None:
    with pytest.raises(ProblemError) as excinfo:
        _hs256_verifier().verify(token)
    assert excinfo.value.status == 401
    assert excinfo.value.slug == "unauthorized"


def _rsa_keypair() -> tuple[Any, Any]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()
    return private_key, public_key


def _ec_keypair() -> tuple[Any, Any]:
    private_key = ec.generate_private_key(ec.SECP256R1())
    public_key = private_key.public_key()
    return private_key, public_key


def _asymmetric_verifier(public_key: Any) -> JwtTokenVerifier:
    return JwtTokenVerifier(
        key_resolver=lambda _token: public_key,
        algorithms=ASYMMETRIC_ALGORITHMS,
        audience=AUDIENCE,
        issuer=ISSUER,
    )


@pytest.mark.parametrize(
    ("algorithm", "keypair"), [("RS256", _rsa_keypair), ("ES256", _ec_keypair)]
)
def test_asymmetric_verifier_accepts_pinned_algorithms(
    algorithm: str, keypair: Callable[[], tuple[Any, Any]]
) -> None:
    private_key, public_key = keypair()
    now = int(time.time())
    token = pyjwt.encode(
        {"sub": "asym-sub", "aud": AUDIENCE, "iss": ISSUER, "exp": now + 60},
        private_key,
        algorithm=algorithm,
    )
    claims = _asymmetric_verifier(public_key).verify(token)
    assert claims.sub == "asym-sub"


def test_asymmetric_verifier_rejects_hs256() -> None:
    _, public_key = _rsa_keypair()
    token = _hs256_token()
    with pytest.raises(ProblemError) as excinfo:
        _asymmetric_verifier(public_key).verify(token)
    assert excinfo.value.status == 401


def test_asymmetric_verifier_rejects_expired_tokens() -> None:
    private_key, public_key = _rsa_keypair()
    token = pyjwt.encode(
        {"sub": "asym-sub", "aud": AUDIENCE, "iss": ISSUER, "exp": int(time.time()) - 10},
        private_key,
        algorithm="RS256",
    )
    with pytest.raises(ProblemError):
        _asymmetric_verifier(public_key).verify(token)


def test_build_token_verifier_uses_hs256_outside_production(
    settings_factory: Callable[..., Any],
    mint_token: Callable[..., str],
) -> None:
    verifier = build_token_verifier(settings_factory())
    assert verifier.verify(mint_token(sub="built-sub")).sub == "built-sub"


def test_unconfigured_verifier_raises_503(settings_factory: Callable[..., Any]) -> None:
    verifier = build_token_verifier(settings_factory(supabase_jwt_secret=None, supabase_url=None))
    with pytest.raises(ProblemError) as excinfo:
        verifier.verify("any-token")
    assert excinfo.value.status == 503
    assert excinfo.value.slug == "auth-not-configured"


def test_me_requires_a_bearer_token(client: TestClient) -> None:
    response = client.get("/api/v1/me")
    assert response.status_code == 401
    assert response.json()["type"] == "urn:admitiq:problem:unauthorized"
    assert response.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize("header", ["Bearer", "Basic abc", "Bearer   "])
def test_me_rejects_malformed_authorization_headers(client: TestClient, header: str) -> None:
    response = client.get("/api/v1/me", headers={"Authorization": header})
    assert response.status_code == 401


def test_me_rejects_invalid_tokens(client: TestClient, mint_token: Callable[..., str]) -> None:
    cases = {
        "malformed": _auth("not-a-jwt"),
        "expired": _auth(mint_token(expires_in=-10)),
        "wrong-audience": _auth(mint_token(audience="other")),
        "wrong-issuer": _auth(mint_token(issuer="https://evil.example/auth/v1")),
        "wrong-secret": _auth(mint_token(secret="another-secret-0123456789abcdefghijghij")),
    }
    for name, headers in cases.items():
        response = client.get("/api/v1/me", headers=headers)
        assert response.status_code == 401, name
        assert response.json()["type"] == "urn:admitiq:problem:unauthorized", name


def test_me_creates_a_student_user_on_first_sight(
    client: TestClient, db_session: Session, mint_token: Callable[..., str]
) -> None:
    token = mint_token(sub="new-sub", email="new.student@example.test")

    first = client.get("/api/v1/me", headers=_auth(token))
    second = client.get("/api/v1/me", headers=_auth(token))

    assert first.status_code == second.status_code == 200
    assert first.json()["id"] == second.json()["id"]
    assert first.json() == {
        "id": first.json()["id"],
        "email": "new.student@example.test",
        "role": "student",
        "display_name": "new.student",
    }
    count = db_session.execute(
        select(func.count()).select_from(User).where(User.external_subject_id == "new-sub")
    ).scalar_one()
    assert count == 1


def test_me_updates_email_and_last_seen(
    client: TestClient,
    db_session: Session,
    create_user: Callable[..., User],
    mint_token: Callable[..., str],
) -> None:
    user = create_user(email="old@example.test", subject="email-sub")
    assert user.last_seen_at is None

    response = client.get(
        "/api/v1/me", headers=_auth(mint_token(sub="email-sub", email="new@example.test"))
    )

    assert response.status_code == 200
    db_session.refresh(user)
    assert user.email == "new@example.test"
    assert user.last_seen_at is not None


def test_token_role_claim_is_ignored(
    client: TestClient,
    db_session: Session,
    mint_token: Callable[..., str],
) -> None:
    token = mint_token(sub="role-claim-sub", extra={"role": "admin"})
    response = client.get("/api/v1/me", headers=_auth(token))

    assert response.status_code == 200
    assert response.json()["role"] == "student"
    user = db_session.execute(
        select(User).where(User.external_subject_id == "role-claim-sub")
    ).scalar_one()
    assert user.role is UserRole.STUDENT


def test_database_role_wins_over_token_claim(
    client: TestClient,
    create_user: Callable[..., User],
    mint_token: Callable[..., str],
) -> None:
    create_user(email="db-admin@example.test", role=UserRole.ADMIN, subject="db-admin-sub")
    token = mint_token(sub="db-admin-sub", extra={"role": "student"})

    response = client.get("/api/v1/me", headers=_auth(token))
    assert response.status_code == 200
    assert response.json()["role"] == "admin"


def test_inactive_user_is_forbidden(
    client: TestClient,
    create_user: Callable[..., User],
    mint_token: Callable[..., str],
) -> None:
    create_user(email="disabled@example.test", subject="disabled-sub", is_active=False)
    response = client.get("/api/v1/me", headers=_auth(mint_token(sub="disabled-sub")))
    assert response.status_code == 403
    assert response.json()["type"] == "urn:admitiq:problem:forbidden"


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(pyjwt.DecodeError("Not enough segments"), id="decode-error"),
        pytest.param(pyjwt.PyJWKClientError("Unable to find a signing key"), id="jwks-error"),
    ],
)
def test_key_resolution_token_errors_are_401(error: Exception) -> None:
    """A malformed token must be a 401 even when it fails before jwt.decode."""

    def resolver(_token: str) -> Any:
        raise error

    verifier = JwtTokenVerifier(
        key_resolver=resolver,
        algorithms=ASYMMETRIC_ALGORITHMS,
        audience=AUDIENCE,
        issuer=ISSUER,
    )
    with pytest.raises(ProblemError) as excinfo:
        verifier.verify("malformed-token")
    assert excinfo.value.status == 401
    assert excinfo.value.slug == "unauthorized"


def test_key_resolution_verifier_unavailable_is_503() -> None:
    def resolver(_token: str) -> Any:
        raise TokenVerifierUnavailable("The authentication key set could not be fetched.")

    verifier = JwtTokenVerifier(
        key_resolver=resolver,
        algorithms=ASYMMETRIC_ALGORITHMS,
        audience=AUDIENCE,
        issuer=ISSUER,
    )
    with pytest.raises(ProblemError) as excinfo:
        verifier.verify("token")
    assert excinfo.value.status == 503
    assert excinfo.value.slug == "service-unavailable"


@pytest.mark.parametrize(
    ("error", "expected_status"),
    [
        pytest.param(pyjwt.DecodeError("Not enough segments"), 401, id="decode-error"),
        pytest.param(pyjwt.PyJWKClientError("Unable to find a signing key"), 401, id="jwks-error"),
        pytest.param(
            pyjwt.PyJWKClientConnectionError("JWKS endpoint unreachable"),
            503,
            id="jwks-connection-error",
        ),
    ],
)
def test_jwks_mode_maps_key_lookup_failures(
    settings_factory: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    expected_status: int,
) -> None:
    """The real JWKS resolver maps token errors to 401 and outages to 503."""

    class FailingJWKClient:
        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            pass

        def get_signing_key_from_jwt(self, _token: str) -> Any:
            raise error

    monkeypatch.setattr(security, "PyJWKClient", FailingJWKClient)
    verifier = build_token_verifier(
        settings_factory(supabase_url="https://project.supabase.co", supabase_jwt_secret=None)
    )
    with pytest.raises(ProblemError) as excinfo:
        verifier.verify("token")
    assert excinfo.value.status == expected_status


def test_require_roles_returns_401_403_and_allows_admin(
    app: FastAPI,
    create_user: Callable[..., User],
    mint_token: Callable[..., str],
) -> None:
    @app.get("/api/v1/admin/test-only")
    def admin_only(
        user: Annotated[User, Depends(require_roles(UserRole.ADMIN))],
    ) -> dict[str, str]:
        return {"role": user.role.value}

    client = TestClient(app)
    assert client.get("/api/v1/admin/test-only").status_code == 401

    student = create_user(email="plain-student@example.test", subject="plain-student-sub")
    student_response = client.get(
        "/api/v1/admin/test-only",
        headers=_auth(mint_token(sub=student.external_subject_id, email=student.email)),
    )
    assert student_response.status_code == 403
    assert student_response.json()["type"] == "urn:admitiq:problem:forbidden"

    admin = create_user(
        email="real-admin@example.test", role=UserRole.ADMIN, subject="real-admin-sub"
    )
    admin_response = client.get(
        "/api/v1/admin/test-only",
        headers=_auth(mint_token(sub=admin.external_subject_id, email=admin.email)),
    )
    assert admin_response.status_code == 200
    assert admin_response.json() == {"role": "admin"}


def test_auth_not_configured_returns_503(
    app_factory: Callable[..., FastAPI],
    mint_token: Callable[..., str],
) -> None:
    app = app_factory(supabase_jwt_secret=None, supabase_url=None)
    response = TestClient(app).get("/api/v1/me", headers=_auth(mint_token()))
    assert response.status_code == 503
    assert response.json()["type"] == "urn:admitiq:problem:auth-not-configured"


def _claims(sub: str, email: str | None = None) -> TokenClaims:
    return TokenClaims(sub=sub, email=email, exp=int(time.time()) + 60)


def test_resolve_user_is_idempotent(db_session: Session) -> None:
    claims = _claims("idempotent-sub", "idempotent@example.test")

    first = security.resolve_user(db_session, claims)
    second = security.resolve_user(db_session, claims)

    assert first.id == second.id
    count = db_session.execute(
        select(func.count()).select_from(User).where(User.external_subject_id == claims.sub)
    ).scalar_one()
    assert count == 1


def test_resolve_user_survives_a_concurrent_insert(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A row inserted between our SELECT and INSERT must not 500."""
    original = security._insert_user_if_absent

    def racing_insert(db: Session, *, subject: str, email: str | None, now: Any) -> None:
        db.add(User(external_subject_id=subject, email=None, role=UserRole.STUDENT))
        db.flush()
        original(db, subject=subject, email=email, now=now)

    monkeypatch.setattr(security, "_insert_user_if_absent", racing_insert)

    user = security.resolve_user(db_session, _claims("race-sub", "race@example.test"))

    assert user.external_subject_id == "race-sub"
    assert (
        db_session.execute(
            select(func.count()).select_from(User).where(User.external_subject_id == "race-sub")
        ).scalar_one()
        == 1
    )


def test_resolve_user_keeps_an_existing_accounts_email(
    db_session: Session, create_user: Callable[..., User]
) -> None:
    owner = create_user(email="shared@example.test", subject="owner-sub")

    user = security.resolve_user(db_session, _claims("new-sub", "shared@example.test"))

    assert user.external_subject_id == "new-sub"
    assert user.email is None
    assert owner.email == "shared@example.test"


def test_resolve_user_does_not_take_another_accounts_email_on_update(
    db_session: Session, create_user: Callable[..., User]
) -> None:
    create_user(email="taken@example.test", subject="owner-sub")
    other = create_user(email="other@example.test", subject="other-sub")

    user = security.resolve_user(db_session, _claims("other-sub", "taken@example.test"))

    assert user.id == other.id
    assert user.email == "other@example.test"


def test_assign_email_keeps_the_stored_email_when_a_concurrent_claim_wins(
    db_session: Session,
    create_user: Callable[..., User],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The unique-constraint race after the owner check is swallowed, not raised."""
    user = create_user(email="stored@example.test", subject="assign-sub")

    def racing_flush(*_args: Any, **_kwargs: Any) -> None:
        raise IntegrityError("simulated", {}, Exception("duplicate key value"))

    monkeypatch.setattr(db_session, "flush", racing_flush)

    security._assign_email(db_session, user, "raced@example.test")

    monkeypatch.undo()
    db_session.refresh(user)
    assert user.email == "stored@example.test"
