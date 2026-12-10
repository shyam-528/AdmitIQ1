"""Public, guest-allowed prediction endpoint.

Only TNEA is supported in Phase 3. The deterministic engine runs in
:mod:`app.services.predictions`; this router validates the pathway and returns
the structured shortlist. No search engine, crawler or LLM is called here.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import SettingsDep
from app.api.problem_responses import problem_responses
from app.core.problems import ProblemError
from app.core.security import DbSession
from app.schemas.predictions import (
    SUPPORTED_PATHWAY_ID,
    PredictionRequest,
    PredictionResponse,
)
from app.services.pathways import get_pathway
from app.services.predictions import run_tnea_prediction

router = APIRouter(prefix="/predictions", tags=["predictions"])


def _reject_unsupported_pathway(pathway_id: str) -> None:
    """Return a 422 problem for any pathway other than TNEA."""
    if pathway_id == SUPPORTED_PATHWAY_ID:
        return
    known = get_pathway(pathway_id) is not None
    if known:
        detail = (
            f"Pathway {pathway_id!r} is not supported yet; Phase 3 supports only "
            f"{SUPPORTED_PATHWAY_ID!r} (TNEA)."
        )
    else:
        detail = (
            f"Unknown pathway {pathway_id!r}; Phase 3 supports only "
            f"{SUPPORTED_PATHWAY_ID!r} (TNEA)."
        )
    raise ProblemError(
        "not-supported-yet",
        "Not supported yet",
        422,
        detail=detail,
        extensions={"pathway_id": pathway_id},
    )


@router.post(
    "",
    response_model=PredictionResponse,
    summary="Compute a ranked TNEA shortlist",
    responses=problem_responses(422, 503),
)
def create_prediction(
    request: PredictionRequest,
    db: DbSession,
    settings: SettingsDep,
) -> PredictionResponse:
    """Compute Likely/Possible/Ambitious bands for a TNEA student.

    Guest requests are allowed (no bearer token required). Only the TNEA
    pathway is supported in Phase 3; other pathway ids return a
    ``not-supported-yet`` problem. Every comparison uses verified records only
    and the response discloses the year, category, quota, round, metric type
    and source behind each one.
    """
    _reject_unsupported_pathway(request.pathway_id)
    return run_tnea_prediction(db, request.answers, settings)
