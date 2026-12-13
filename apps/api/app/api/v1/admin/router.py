"""Aggregated admin router mounted under ``/api/v1/admin``."""

from fastapi import APIRouter

from app.api.v1.admin import (
    admission_records,
    campuses,
    colleges,
    counselling_rounds,
    courses,
    eligibility_rules,
    fees,
    imports,
)

router = APIRouter()
router.include_router(colleges.router)
router.include_router(campuses.router)
router.include_router(courses.router)
router.include_router(fees.router)
router.include_router(eligibility_rules.router)
router.include_router(counselling_rounds.router)
router.include_router(imports.router)
router.include_router(admission_records.router)
