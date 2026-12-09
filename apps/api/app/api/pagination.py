"""Shared limit/offset pagination for every list endpoint.

List responses are plain JSON arrays; the page metadata travels in the
``X-Total-Count`` response header (exposed through CORS in ``app.main``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Query, Response
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100


@dataclass(frozen=True)
class PaginationParams:
    """Validated ``limit``/``offset`` pair."""

    limit: int
    offset: int


def pagination_params(
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PaginationParams:
    """Parse and bound the pagination query parameters."""
    return PaginationParams(limit=limit, offset=offset)


Pagination = Annotated[PaginationParams, Depends(pagination_params)]


def paginate[T](
    db: Session, statement: Select[T], pagination: PaginationParams
) -> tuple[list[T], int]:
    """Run ``statement`` for one page and count every matching row.

    The caller must already have applied the deterministic ordering; the count
    query strips it but keeps filters and joins.
    """
    count_statement = select(func.count()).select_from(statement.order_by(None).subquery())
    total = db.execute(count_statement).scalar_one()
    rows = db.execute(statement.limit(pagination.limit).offset(pagination.offset)).scalars().all()
    return list(rows), total


def set_total_count(response: Response, total: int) -> None:
    """Write the total number of matching rows to the response header."""
    response.headers["X-Total-Count"] = str(total)
