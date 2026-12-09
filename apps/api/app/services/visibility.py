"""Student-facing visibility rules shared by the public read services.

Development and test fixtures are marked ``is_synthetic``. They stay visible
in development and test, and are excluded from every public read when
``ENV=production`` (AGENTS.md section 5). Admin services never call this
helper, so the admin dashboard still sees the full table.
"""

from __future__ import annotations

from sqlalchemy import Select
from sqlalchemy.orm import InstrumentedAttribute

from app.core.config import Environment, Settings


def hides_synthetic_rows(settings: Settings) -> bool:
    """Whether synthetic fixture rows must be hidden from students."""
    return settings.env is Environment.PRODUCTION


def exclude_synthetic[T](
    statement: Select[T], column: InstrumentedAttribute[bool], settings: Settings
) -> Select[T]:
    """Filter ``is_synthetic`` rows out of a public query in production.

    Callers pass the model's ``is_synthetic`` column, so the helper stays
    generic over any table that has the flag.
    """
    if hides_synthetic_rows(settings):
        return statement.where(column.is_(False))
    return statement
