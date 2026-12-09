"""Authenticated account endpoints."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict

from app.core.problems import PROBLEM_JSON
from app.core.security import get_current_user
from app.db.models import User
from app.db.models.enums import UserRole
from app.schemas.problem import ProblemDetails

router = APIRouter(tags=["accounts"])


class MeResponse(BaseModel):
    """Public view of the signed-in account."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str | None
    role: UserRole
    display_name: str | None


@router.get(
    "/me",
    response_model=MeResponse,
    summary="Get the signed-in account",
    responses={
        401: {
            "description": "Missing or invalid bearer token.",
            "content": {PROBLEM_JSON: {"schema": ProblemDetails.model_json_schema()}},
        }
    },
)
def read_me(user: Annotated[User, Depends(get_current_user)]) -> MeResponse:
    """Return the account identified by the bearer token."""
    return MeResponse.model_validate(user)
