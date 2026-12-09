"""Public reads hide synthetic fixtures only when ENV=production.

Development and test keep them visible so the fixture data can be exercised;
admin endpoints never apply the filter.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Environment, Settings
from app.db.models import College
from app.db.models.enums import VerificationStatus
from app.services.visibility import exclude_synthetic
from tests.factories import DataFactory

PRODUCTION_SECRET = "production-test-secret-key-0123456789abcdef"
COLLEGES = "/api/v1/colleges"
CAMPUSES = "/api/v1/campuses"
COURSES = "/api/v1/courses"
FEES = "/api/v1/fees"
ELIGIBILITY = "/api/v1/eligibility-rules"
COUNSELLING = "/api/v1/counselling-events"


@pytest.fixture
def production_client(
    client_factory: Callable[..., TestClient],
) -> TestClient:
    """App running with ENV=production (HS256 auth is not allowed there)."""
    return client_factory(
        env=Environment.PRODUCTION,
        secret_key=PRODUCTION_SECRET,
        supabase_jwt_secret=None,
    )


class _SyntheticFlagged(Protocol):
    is_synthetic: bool


def _make_real(db_session: Session, row: _SyntheticFlagged) -> None:
    """Flag a factory row as real (non-synthetic) data."""
    row.is_synthetic = False
    db_session.flush()


def test_college_reads_hide_synthetic_rows_in_production(
    client: TestClient,
    production_client: TestClient,
    factory: DataFactory,
    db_session: Session,
) -> None:
    synthetic = factory.college(code="SYN", name="Test Synthetic College")
    real = factory.college(code="REAL", name="Test Real College")
    _make_real(db_session, real)

    development = client.get(COLLEGES)
    assert {row["code"] for row in development.json()} == {"SYN", "REAL"}

    production = production_client.get(COLLEGES)
    assert [row["code"] for row in production.json()] == ["REAL"]
    assert production.headers["X-Total-Count"] == "1"

    assert client.get(f"{COLLEGES}/{synthetic.id}").status_code == 200
    assert production_client.get(f"{COLLEGES}/{synthetic.id}").status_code == 404
    assert production_client.get(f"{COLLEGES}/{real.id}").status_code == 200


def test_college_detail_hides_synthetic_children_in_production(
    client: TestClient,
    production_client: TestClient,
    factory: DataFactory,
    db_session: Session,
) -> None:
    college = factory.college()
    _make_real(db_session, college)
    campus = factory.campus(college)
    _make_real(db_session, campus)
    factory.course(college, campus=campus)
    factory.placement_statistic(college)
    document = factory.source_document()
    fee = factory.fee(
        college,
        source_document=document,
        verification_status=VerificationStatus.APPROVED,
    )
    _make_real(db_session, fee)

    development = client.get(f"{COLLEGES}/{college.id}").json()
    assert len(development["campuses"]) == 1
    assert len(development["courses"]) == 1
    assert len(development["placement_statistics"]) == 1
    assert len(development["latest_fees"]) == 1

    production = production_client.get(f"{COLLEGES}/{college.id}").json()
    assert [row["id"] for row in production["campuses"]] == [str(campus.id)]
    assert production["courses"] == []
    assert production["placement_statistics"] == []
    assert [row["id"] for row in production["latest_fees"]] == [str(fee.id)]


def test_catalog_lists_hide_synthetic_rows_in_production(
    client: TestClient,
    production_client: TestClient,
    factory: DataFactory,
    db_session: Session,
) -> None:
    college = factory.college()
    synthetic_campus = factory.campus(college)
    real_campus = factory.campus(college)
    _make_real(db_session, real_campus)
    synthetic_course = factory.course(college)
    real_course = factory.course(college)
    _make_real(db_session, real_course)

    for url, synthetic_id, real_id in (
        (CAMPUSES, synthetic_campus.id, real_campus.id),
        (COURSES, synthetic_course.id, real_course.id),
    ):
        development_ids = {row["id"] for row in client.get(url).json()}
        assert {str(synthetic_id), str(real_id)} <= development_ids

        production = production_client.get(url)
        assert [row["id"] for row in production.json()] == [str(real_id)]
        assert production.headers["X-Total-Count"] == "1"


def test_sourced_lists_hide_synthetic_rows_in_production(
    client: TestClient,
    production_client: TestClient,
    factory: DataFactory,
    db_session: Session,
) -> None:
    system = factory.admission_system()
    college = factory.college()
    document = factory.source_document()
    synthetic_fee = factory.fee(
        college,
        source_document=document,
        verification_status=VerificationStatus.APPROVED,
    )
    real_fee = factory.fee(
        college,
        source_document=document,
        verification_status=VerificationStatus.APPROVED,
    )
    _make_real(db_session, real_fee)
    synthetic_rule = factory.eligibility_rule(
        system, source_document=document, verification_status=VerificationStatus.APPROVED
    )
    real_rule = factory.eligibility_rule(
        system, source_document=document, verification_status=VerificationStatus.APPROVED
    )
    _make_real(db_session, real_rule)
    synthetic_round = factory.counselling_round(
        system, source_document=document, verification_status=VerificationStatus.APPROVED
    )
    real_round = factory.counselling_round(
        system, source_document=document, verification_status=VerificationStatus.APPROVED
    )
    _make_real(db_session, real_round)

    for url, synthetic_id, real_id in (
        (FEES, synthetic_fee.id, real_fee.id),
        (ELIGIBILITY, synthetic_rule.id, real_rule.id),
        (COUNSELLING, synthetic_round.id, real_round.id),
    ):
        development_ids = {row["id"] for row in client.get(url).json()}
        assert {str(synthetic_id), str(real_id)} <= development_ids

        production = production_client.get(url)
        assert [row["id"] for row in production.json()] == [str(real_id)]
        assert production.headers["X-Total-Count"] == "1"


def test_exclude_synthetic_is_a_noop_outside_production() -> None:
    statement = select(College)
    for env in (Environment.DEVELOPMENT, Environment.TEST):
        settings = Settings(_env_file=None, env=env)
        assert exclude_synthetic(statement, College.is_synthetic, settings) is statement

    production = Settings(
        _env_file=None,
        env=Environment.PRODUCTION,
        secret_key=PRODUCTION_SECRET,
        supabase_jwt_secret=None,
    )
    filtered = exclude_synthetic(statement, College.is_synthetic, production)
    assert filtered is not statement
    assert filtered.whereclause is not None


def test_admin_endpoints_keep_returning_synthetic_rows(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    synthetic = factory.college(code="ADMIN-SYN")

    response = client.get("/api/v1/admin/colleges", headers=admin_headers)

    assert response.status_code == 200
    assert str(synthetic.id) in {row["id"] for row in response.json()}


def test_public_sourced_responses_embed_source_url_and_title(
    client: TestClient, factory: DataFactory
) -> None:
    system = factory.admission_system()
    college = factory.college()
    document = factory.source_document()
    fee = factory.fee(
        college, source_document=document, verification_status=VerificationStatus.APPROVED
    )
    rule = factory.eligibility_rule(
        system, source_document=document, verification_status=VerificationStatus.APPROVED
    )
    round_row = factory.counselling_round(
        system, source_document=document, verification_status=VerificationStatus.APPROVED
    )

    for url, row in ((FEES, fee), (ELIGIBILITY, rule), (COUNSELLING, round_row)):
        body = client.get(url).json()
        match = next(item for item in body if item["id"] == str(row.id))
        assert match["source_document_id"] == str(document.id)
        assert match["source_url"] == document.url
        assert match["source_title"] == document.title
