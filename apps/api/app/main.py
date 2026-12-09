"""Uvicorn entry point.

The application factory lives in :mod:`app.factory`; this module only
instantiates the app for ``uvicorn app.main:app``. Import ``create_app`` from
``app.factory`` when you need the factory without building an app.
"""

from app.factory import create_app

app = create_app()

__all__ = ["app", "create_app"]
