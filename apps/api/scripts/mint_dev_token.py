"""Mint a local HS256 bearer token for manual API testing.

Development only. The API verifies production Supabase tokens against JWKS, so
this script refuses to run when ``ENV=production`` or when ``SUPABASE_URL`` is
configured. The token only identifies a subject; the account's role still comes
from the ``users`` table, so run ``python -m app.cli set-role`` afterwards.

Run it from the repository root so the root ``.env`` is read:

    apps\\api\\.venv\\Scripts\\python.exe apps\\api\\scripts\\mint_dev_token.py ^
        --email admin@example.com
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Sequence

import jwt

from app.core.config import Environment, get_settings


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mint_dev_token.py",
        description="Mint a development HS256 bearer token (never for production).",
    )
    parser.add_argument("--sub", default="local-admin", help="Stable subject identifier.")
    parser.add_argument("--email", default="admin@example.com", help="Email claim for the account.")
    parser.add_argument("--hours", type=int, default=12, help="Token lifetime in hours.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Print one signed token, or a clear error and a non-zero exit code."""
    args = _build_parser().parse_args(argv)
    if args.hours <= 0:
        print("error: --hours must be greater than zero.", file=sys.stderr)
        return 2

    settings = get_settings()
    if settings.env is Environment.PRODUCTION:
        print("error: refusing to mint a development token in production.", file=sys.stderr)
        return 1
    if settings.supabase_url:
        print(
            "error: SUPABASE_URL is configured, so the API verifies tokens with JWKS; "
            "this script only mints local HS256 tokens.",
            file=sys.stderr,
        )
        return 1
    if not settings.supabase_jwt_secret:
        print(
            "error: SUPABASE_JWT_SECRET is empty. Set it in .env (development only) "
            "and restart the API before minting a token.",
            file=sys.stderr,
        )
        return 1

    now = int(time.time())
    payload: dict[str, object] = {
        "sub": args.sub,
        "aud": settings.supabase_jwt_audience,
        "iat": now,
        "exp": now + args.hours * 3600,
    }
    if args.email:
        payload["email"] = args.email
    issuer = settings.resolved_jwt_issuer
    if issuer:
        payload["iss"] = issuer
    print(jwt.encode(payload, settings.supabase_jwt_secret, algorithm="HS256"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
