"""JWT verification and FastAPI authentication/authorisation dependencies.

Supabase Auth issues the tokens. In production they are verified against the
project JWKS (asymmetric algorithms only); development and tests may use an
HS256 shared secret. The token only identifies the account: the role always
comes from the ``users`` row in our database, never from token claims.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Any, Protocol, cast

import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient
from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Environment, Settings
from app.core.problems import (
    ProblemError,
    auth_not_configured,
    forbidden,
    service_unavailable,
    unauthorized,
)
from app.db.models import User
from app.db.models.enums import UserRole
from app.db.session import get_db

logger = logging.getLogger(__name__)

JWKS_PATH = "/auth/v1/.well-known/jwks.json"
ASYMMETRIC_ALGORITHMS = ("RS256", "ES256")
HS256_ALGORITHM = "HS256"


class TokenClaims(BaseModel):
    """The claims this API relies on; unknown claims are kept but ignored."""

    model_config = ConfigDict(extra="allow")

    sub: str
    email: str | None = None
    exp: int


class TokenVerifier(Protocol):
    """Verifies a bearer token and returns its claims."""

    def verify(self, token: str) -> TokenClaims: ...


class TokenVerifierUnavailable(Exception):
    """The verifier could not reach its key source (a 503, not a bad token)."""


class JwtTokenVerifier:
    """PyJWT verifier with pinned algorithms, audience, issuer and expiry checks."""

    def __init__(
        self,
        *,
        key_resolver: Callable[[str], Any],
        algorithms: tuple[str, ...],
        audience: str | None,
        issuer: str | None,
    ) -> None:
        self._key_resolver = key_resolver
        self._algorithms = algorithms
        self._audience = audience
        self._issuer = issuer

    def verify(self, token: str) -> TokenClaims:
        try:
            key = self._key_resolver(token)
        except TokenVerifierUnavailable as exc:
            logger.warning("Token verification is temporarily unavailable: %s", exc)
            service_unavailable()
        except jwt.PyJWTError as exc:
            # Malformed tokens can fail during key resolution (for example a
            # missing key id or an unreadable header) before jwt.decode runs.
            logger.debug("Rejected bearer token: %s", exc)
            unauthorized()
        try:
            payload = jwt.decode(
                token,
                key,
                algorithms=list(self._algorithms),
                audience=self._audience,
                issuer=self._issuer,
                options={"require": ["exp", "sub"]},
            )
        except jwt.PyJWTError as exc:
            logger.debug("Rejected bearer token: %s", exc)
            unauthorized()
        try:
            return TokenClaims.model_validate(payload)
        except ValidationError as exc:
            logger.debug("Bearer token claims are invalid: %s", exc)
            unauthorized()


class UnconfiguredTokenVerifier:
    """Placeholder that fails clearly when authentication is not configured."""

    def verify(self, token: str) -> TokenClaims:
        auth_not_configured()


def _is_jwks_infrastructure_failure(exc: jwt.PyJWKClientError) -> bool:
    """True when the JWKS endpoint could not be reached.

    ``PyJWKClient`` wraps every network failure (including an ``HTTPError`` for
    a 4xx or 5xx response) in ``PyJWKClientConnectionError``, so that type alone
    means authentication is temporarily unavailable. An unknown key id or an
    unusable key set is a token problem instead.
    """
    return isinstance(exc, jwt.PyJWKClientConnectionError)


def build_token_verifier(settings: Settings) -> TokenVerifier:
    """Pick the verification strategy from settings.

    ``supabase_url`` present -> JWKS (RS256/ES256 only, the production path).
    Otherwise an HS256 secret is accepted outside production.
    """
    if settings.supabase_url:
        jwks_client = PyJWKClient(
            f"{settings.supabase_url.rstrip('/')}{JWKS_PATH}",
            cache_keys=True,
            lifespan=settings.auth_jwks_cache_seconds,
        )

        def resolve_jwks_key(token: str) -> Any:
            try:
                return jwks_client.get_signing_key_from_jwt(token).key
            except jwt.PyJWKClientError as exc:
                if _is_jwks_infrastructure_failure(exc):
                    raise TokenVerifierUnavailable(
                        "The authentication key set could not be fetched."
                    ) from exc
                raise

        return JwtTokenVerifier(
            key_resolver=resolve_jwks_key,
            algorithms=ASYMMETRIC_ALGORITHMS,
            audience=settings.supabase_jwt_audience,
            issuer=settings.resolved_jwt_issuer,
        )

    secret = settings.supabase_jwt_secret
    if secret and settings.env is not Environment.PRODUCTION:
        return JwtTokenVerifier(
            key_resolver=lambda _token: secret,
            algorithms=(HS256_ALGORITHM,),
            audience=settings.supabase_jwt_audience,
            issuer=settings.resolved_jwt_issuer,
        )

    return UnconfiguredTokenVerifier()


def get_token_verifier(request: Request) -> TokenVerifier:
    """Return the verifier built for this application instance."""
    verifier = getattr(request.app.state, "token_verifier", None)
    if verifier is None:
        auth_not_configured()
    return cast(TokenVerifier, verifier)


bearer_scheme = HTTPBearer(
    auto_error=False,
    scheme_name="BearerAuth",
    description="Supabase access token sent as 'Authorization: Bearer <token>'.",
)

BearerCredentials = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)]


def _display_name(email: str | None) -> str | None:
    if not email or "@" not in email:
        return None
    return email.split("@", 1)[0]


def _find_user(db: Session, subject: str) -> User | None:
    return db.execute(select(User).where(User.external_subject_id == subject)).scalar_one_or_none()


def _insert_user_if_absent(db: Session, *, subject: str, email: str | None, now: datetime) -> None:
    """Insert the account unless the subject or the email already exists.

    ``ON CONFLICT DO NOTHING`` without a target handles both unique constraints:
    a concurrent request that inserted the subject wins silently, and an email
    that belongs to another account is skipped so that account keeps it.
    """
    db.execute(
        pg_insert(User)
        .values(
            id=uuid.uuid4(),
            external_subject_id=subject,
            email=email,
            display_name=_display_name(email),
            role=UserRole.STUDENT,
            last_seen_at=now,
        )
        .on_conflict_do_nothing()
    )


def _assign_email(db: Session, user: User, email: str | None) -> None:
    """Adopt the token email unless another account already owns it."""
    if email is None or user.email == email:
        return
    owner = db.execute(select(User.id).where(User.email == email, User.id != user.id)).first()
    if owner is not None:
        logger.debug("Keeping the existing email: %s belongs to another account", email)
        return
    try:
        with db.begin_nested():
            user.email = email
            db.flush()
    except IntegrityError:
        # A concurrent request claimed the email first; keep the stored one.
        logger.debug("Keeping the existing email: %s was claimed concurrently", email)


def resolve_user(db: Session, claims: TokenClaims) -> User:
    """Find or create the account for a verified subject and touch last_seen_at.

    The role of a new account is always ``student``; an existing account keeps
    the role stored in the database regardless of token claims. Concurrent
    first requests for the same subject are safe: the insert uses ON CONFLICT
    and the row is re-selected afterwards.
    """
    now = datetime.now(UTC)
    user = _find_user(db, claims.sub)
    if user is None:
        _insert_user_if_absent(db, subject=claims.sub, email=claims.email, now=now)
        user = _find_user(db, claims.sub)
    if user is None:
        # The token email belonged to another account, so the first insert was
        # skipped. Create this account without an email; the owner keeps theirs.
        _insert_user_if_absent(db, subject=claims.sub, email=None, now=now)
        user = _find_user(db, claims.sub)
    if user is None:  # pragma: no cover - the insert cannot fail silently otherwise
        raise ProblemError(
            "user-provisioning-failed",
            "Internal Server Error",
            500,
            detail="The account for this token could not be provisioned.",
        )
    _assign_email(db, user, claims.email)
    user.last_seen_at = now
    db.flush()
    if not user.is_active:
        forbidden("This account is disabled.")
    return user


DbSession = Annotated[Session, Depends(get_db)]


def get_current_user(request: Request, db: DbSession, credentials: BearerCredentials) -> User:
    """Require a valid bearer token and return the matching account."""
    if credentials is None:
        unauthorized("Authentication is required.")
    claims = get_token_verifier(request).verify(credentials.credentials)
    user = resolve_user(db, claims)
    request.state.user_id = str(user.id)
    return user


def require_roles(*roles: UserRole) -> Callable[..., User]:
    """Build a dependency that requires one of the given database roles."""
    allowed = frozenset(roles)

    def dependency(user: Annotated[User, Depends(get_current_user)]) -> User:
        if user.role not in allowed:
            forbidden()
        return user

    return dependency


def extract_token_subject(authorization: str | None, verifier: TokenVerifier) -> str | None:
    """Cheaply verify a bearer token for rate-limit bucketing (no database).

    Returns ``None`` for a missing or invalid token instead of raising, so the
    caller can fall back to the client IP bucket.
    """
    if not authorization:
        return None
    scheme, separator, credentials = authorization.partition(" ")
    if not separator or scheme.lower() != "bearer" or not credentials.strip():
        return None
    try:
        return verifier.verify(credentials.strip()).sub
    except ProblemError as exc:
        # A verifier outage is handled as a 503 by the caller; an invalid token
        # just falls back to the client-IP bucket.
        if exc.slug == "service-unavailable":
            raise
        return None
