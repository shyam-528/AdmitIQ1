"""Version 1 of the public HTTP API."""

from fastapi import APIRouter

from app.api.v1 import (
    campuses,
    colleges,
    counselling_events,
    courses,
    eligibility_rules,
    fees,
    me,
    pathways,
    predictions,
)
from app.api.v1.admin.router import router as admin_router

api_router = APIRouter()
api_router.include_router(me.router)
api_router.include_router(pathways.router)
api_router.include_router(colleges.router)
api_router.include_router(campuses.router)
api_router.include_router(courses.router)
api_router.include_router(fees.router)
api_router.include_router(eligibility_rules.router)
api_router.include_router(counselling_events.router)
api_router.include_router(predictions.router)
api_router.include_router(admin_router)


@api_router.get("/health", tags=["health"])
def health() -> dict[str, str]:
    """Liveness probe under the versioned API prefix."""
    return {"status": "ok"}
