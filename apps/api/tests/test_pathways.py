"""Contract tests for the pathway configuration endpoints."""

from __future__ import annotations

from decimal import Decimal

import pytest
from annotated_types import Ge, Le
from fastapi.testclient import TestClient

from app.schemas.pathway import FieldInputType, PathwayDefinition
from app.schemas.predictions import TneaAnswers
from app.services.pathways import get_pathway, list_pathways

PATHWAY_IDS = ["jee", "neet", "srm", "tnea", "vit"]

EXPECTED_FIELDS: dict[str, set[str]] = {
    "tnea": {
        "board_marks_12th",
        "maths_marks",
        "physics_marks",
        "chemistry_marks",
        "board",
        "exam_year",
        "category",
        "nativity_eligibility",
        "preferred_districts",
        "preferred_branches",
        "college_type_preference",
        "annual_budget",
    },
    "jee": {
        "jee_main_percentile",
        "jee_main_rank",
        "jee_advanced_rank",
        "category",
        "category_rank",
        "exam_year",
        "preferred_branches",
        "preferred_states",
        "college_type",
        "annual_budget",
    },
    "srm": {
        "exam",
        "rank_or_score_type",
        "rank_or_score",
        "exam_year",
        "preferred_campus",
        "preferred_course",
        "annual_budget",
        "scholarship_preference",
    },
    "vit": {
        "exam",
        "rank_or_score_type",
        "rank_or_score",
        "exam_year",
        "preferred_campus",
        "preferred_course",
        "annual_budget",
        "scholarship_preference",
    },
    "neet": {
        "neet_score",
        "all_india_rank",
        "category",
        "category_rank",
        "exam_year",
        "domicile_state",
        "counselling_preference",
        "college_type_preference",
        "annual_budget",
    },
}


def test_list_pathways_returns_all_five(public_client: TestClient) -> None:
    response = public_client.get("/api/v1/pathways")
    assert response.status_code == 200
    payload = response.json()
    assert [item["id"] for item in payload] == PATHWAY_IDS
    for item in payload:
        assert set(item) == {"id", "name", "description"}


def test_pathway_order_is_stable() -> None:
    assert [pathway.id for pathway in list_pathways()] == PATHWAY_IDS


@pytest.mark.parametrize("pathway_id", PATHWAY_IDS)
def test_form_schema_validates_against_the_pydantic_model(
    pathway_id: str, public_client: TestClient
) -> None:
    response = public_client.get(f"/api/v1/pathways/{pathway_id}/form-schema")
    assert response.status_code == 200
    definition = PathwayDefinition.model_validate(response.json())
    assert definition.id == pathway_id
    assert {field.id for field in definition.fields} == EXPECTED_FIELDS[pathway_id]


@pytest.mark.parametrize("pathway_id", ["jee", "neet", "tnea"])
def test_category_field_is_flagged_needs_verification(pathway_id: str) -> None:
    definition = get_pathway(pathway_id)
    assert definition is not None
    category = next(field for field in definition.fields if field.id == "category")
    assert category.needs_verification is True


@pytest.mark.parametrize("pathway_id", PATHWAY_IDS)
def test_select_fields_have_options_or_guidance(pathway_id: str) -> None:
    definition = get_pathway(pathway_id)
    assert definition is not None
    for field in definition.fields:
        if field.input_type in (FieldInputType.SELECT, FieldInputType.MULTISELECT):
            assert field.options or field.help_text, field.id


def test_tnea_schema_fields_match_the_pathway_definition() -> None:
    definition = get_pathway("tnea")
    assert definition is not None

    schema_fields = TneaAnswers.model_fields
    assert {field.id for field in definition.fields} == set(schema_fields)
    for field in definition.fields:
        assert schema_fields[field.id].is_required() is field.required, field.id


def _schema_bounds(field_id: str) -> tuple[Decimal | None, Decimal | None]:
    """The ge/le constraints Pydantic recorded for one TneaAnswers field."""
    metadata = TneaAnswers.model_fields[field_id].metadata
    lower = next((Decimal(str(item.ge)) for item in metadata if isinstance(item, Ge)), None)
    upper = next((Decimal(str(item.le)) for item in metadata if isinstance(item, Le)), None)
    return lower, upper


def test_tnea_pathway_bounds_match_the_schema_bounds() -> None:
    definition = get_pathway("tnea")
    assert definition is not None

    for field in definition.fields:
        lower, upper = _schema_bounds(field.id)
        if field.min is not None:
            assert lower == Decimal(str(field.min)), field.id
        if field.max is not None:
            assert upper == Decimal(str(field.max)), field.id
    # The three subject marks are capped at 100 in both definitions.
    for field_id in ("maths_marks", "physics_marks", "chemistry_marks"):
        field = next(item for item in definition.fields if item.id == field_id)
        assert (field.min, field.max) == (0, 100), field_id
        assert _schema_bounds(field_id) == (Decimal(0), Decimal(100)), field_id


def test_unknown_pathway_returns_problem_details(public_client: TestClient) -> None:
    response = public_client.get("/api/v1/pathways/does-not-exist/form-schema")
    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    body = response.json()
    assert body["type"] == "urn:admitiq:problem:pathway-not-found"
    assert body["title"] == "Pathway not found"
    assert body["status"] == 404
    assert body["instance"] == "/api/v1/pathways/does-not-exist/form-schema"
    assert "does-not-exist" in body["detail"]
