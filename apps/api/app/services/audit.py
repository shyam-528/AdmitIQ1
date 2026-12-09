"""Admin audit trail helpers.

Every admin mutation records one :class:`AdminAuditLog` row with the actor, a
stable action name, the affected entity, a human summary, JSON-safe before and
after states and the request id of the request that caused it.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any

from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import Session

from app.core.request_context import get_request_id
from app.db.models import AdminAuditLog, User


def json_safe(value: Any) -> Any:
    """Convert model values into something ``json.dumps`` and JSONB accept."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Enum):
        return json_safe(value.value)
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [json_safe(item) for item in value]
    return str(value)


def row_state(row: object) -> dict[str, Any]:
    """Snapshot every mapped column of an ORM row as JSON-safe values."""
    mapper = sa_inspect(type(row))
    return {
        attribute.key: json_safe(getattr(row, attribute.key)) for attribute in mapper.column_attrs
    }


def record_admin_action(
    db: Session,
    *,
    actor: User,
    action: str,
    entity_type: str,
    entity_id: uuid.UUID,
    summary: str,
    before_state: Mapping[str, Any] | None = None,
    after_state: Mapping[str, Any] | None = None,
) -> AdminAuditLog:
    """Append one admin audit row to the current transaction."""
    entry = AdminAuditLog(
        actor_id=actor.id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        summary=summary,
        before_state=None if before_state is None else json_safe(before_state),
        after_state=None if after_state is None else json_safe(after_state),
        request_id=get_request_id(),
    )
    db.add(entry)
    db.flush()
    return entry
