"""Campus list queries."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.pagination import PaginationParams, paginate
from app.core.config import Settings
from app.db.models import Campus
from app.services.references import conflict
from app.services.visibility import exclude_synthetic


def ensure_campus_code_available(
    db: Session,
    college_id: uuid.UUID,
    code: str,
    *,
    exclude_id: uuid.UUID | None = None,
) -> None:
    """Raise a 409 problem when the college already has a campus with ``code``."""
    statement = select(Campus.id).where(Campus.college_id == college_id, Campus.code == code)
    if exclude_id is not None:
        statement = statement.where(Campus.id != exclude_id)
    if db.execute(statement).first() is not None:
        conflict(f"Campus code {code!r} is already in use for this college.")


def list_campuses(
    db: Session,
    pagination: PaginationParams,
    *,
    settings: Settings | None = None,
    college_id: uuid.UUID | None = None,
    state: str | None = None,
    city: str | None = None,
) -> tuple[list[Campus], int]:
    """Filter campuses by college and location.

    Public endpoints pass ``settings`` so synthetic rows are hidden in
    production; admin endpoints omit it.
    """
    statement = select(Campus)
    if settings is not None:
        statement = exclude_synthetic(statement, Campus.is_synthetic, settings)
    if college_id is not None:
        statement = statement.where(Campus.college_id == college_id)
    if state:
        statement = statement.where(Campus.state == state)
    if city:
        statement = statement.where(Campus.city == city)
    statement = statement.order_by(Campus.name, Campus.id)
    return paginate(db, statement, pagination)
