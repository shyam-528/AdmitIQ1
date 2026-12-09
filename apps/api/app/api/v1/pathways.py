"""Read-only pathway configuration endpoints.

The web client renders its dynamic forms from these responses; no database is
touched and no prediction logic lives here.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.core.problems import PROBLEM_JSON, ProblemError
from app.schemas.pathway import PathwayDefinition, PathwaySummary
from app.schemas.problem import ProblemDetails
from app.services.pathways import get_pathway, list_pathway_summaries

router = APIRouter(prefix="/pathways", tags=["pathways"])


@router.get("", response_model=list[PathwaySummary], summary="List admission pathways")
def list_pathways() -> list[PathwaySummary]:
    """Return every configured pathway: TNEA, JEE, SRM, VIT and NEET."""
    return list_pathway_summaries()


@router.get(
    "/{pathway_id}/form-schema",
    response_model=PathwayDefinition,
    summary="Get one pathway form definition",
    responses={
        404: {
            "description": "No pathway is configured with this id.",
            "content": {
                PROBLEM_JSON: {"schema": ProblemDetails.model_json_schema()},
            },
        }
    },
)
def get_form_schema(pathway_id: str) -> PathwayDefinition:
    """Return the declarative form definition for one pathway."""
    pathway = get_pathway(pathway_id)
    if pathway is None:
        raise ProblemError(
            "pathway-not-found",
            "Pathway not found",
            404,
            detail=f"No pathway is configured with id {pathway_id!r}.",
        )
    return pathway
