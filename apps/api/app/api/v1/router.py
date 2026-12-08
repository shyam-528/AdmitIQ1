"""Version 1 of the public HTTP API."""

from fastapi import APIRouter

from app.api.v1 import pathways

api_router = APIRouter()
api_router.include_router(pathways.router)


@api_router.get("/health", tags=["health"])
def health() -> dict[str, str]:
    """Liveness probe under the versioned API prefix."""
    return {"status": "ok"}
