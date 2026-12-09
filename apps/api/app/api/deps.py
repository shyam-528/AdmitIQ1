"""Dependencies shared by the API routers."""

from __future__ import annotations

from typing import Annotated, cast

from fastapi import Depends, Request

from app.core.config import Settings


def get_app_settings(request: Request) -> Settings:
    """Return the settings this application instance was created with.

    Reading them from ``app.state`` (instead of the cached process settings)
    means tests and alternate deployments get exactly the configuration they
    passed to :func:`app.main.create_app`.
    """
    return cast(Settings, request.app.state.settings)


SettingsDep = Annotated[Settings, Depends(get_app_settings)]
