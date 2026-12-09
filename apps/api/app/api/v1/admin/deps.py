"""Role dependencies shared by the admin routers."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.core.security import require_roles
from app.db.models import User
from app.db.models.enums import UserRole

AdminUser = Annotated[User, Depends(require_roles(UserRole.ADMIN))]
AdminOrReviewer = Annotated[User, Depends(require_roles(UserRole.ADMIN, UserRole.REVIEWER))]
