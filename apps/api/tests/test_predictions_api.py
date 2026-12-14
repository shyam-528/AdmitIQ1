"""Prediction API and TNEA orchestration tests.

Every fixture is obviously synthetic ("Test ...", ``is_synthetic=True``) and
every cutoff is an invented number for the fixture, never a realistic one.
Rules are inserted through the database so the rule-loading service is
exercised, and records are inserted directly with their real natural/content
hashes.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Environment
from app.db.models import (
    AdmissionRecord,
    AdmissionSystem,
    BranchTaxonomy,
    Campus,
    CategoryCode,
    College,
    CounsellingRound,
    Course,
    EligibilityRule,
    Examination,
    FeeStructure,
    SourceDocument,
)
from app.db.models.enums import (
    ExtractionMethod,
    FeeType,
    MetricType,
    VerificationStatus,
)
from app.research.imports.hashing import AdmissionRecordKey, content_hash, natural_key_hash
from app.services.sourced import compute_content_hash
from tests.factories import DataFactory

API = "/api/v1/predictions"
VERIFIED = (VerificationStatus.AUTO_VERIFIED, VerificationStatus.APPROVED)
VERIFIED_AT = datetime(2026, 1, 1, tzinfo=UTC)

FORMULA_VALUE: dict[str, Any] = {
    "maximum_total": 200,
    "subject_maxima": {"mathematics": 100, "physics": 50, "chemistry": 50},
    "normalised_subject_max": 100,
    "weights": {"mathematics": 1.0, "physics": 0.5, "chemistry": 0.5},
    "rounding": "not specified in the official document",
    "published_aggregate_decimals": 3,
}
MINIMUM_VALUE: dict[str, Any] = {
    "pcm_average_percent": {"OC": 45.0, "BC": 40.0},
    "rounding": "rounding is not considered for minimum eligibility",
}
NORMALISATION_VALUE: dict[str, Any] = {
    "method": "equate subject marks to the Tamil Nadu State Board pattern",
    "example": "(60/90)*100 = 66.66%",
}
MERIT_VALUE: dict[str, Any] = {"order": ["mathematics_percentage", "physics_percentage"]}

RULE_VALUES: dict[str, dict[str, Any]] = {
    "TNEA_CUTOFF_FORMULA": FORMULA_VALUE,
    "TNEA_MINIMUM_ELIGIBILITY": MINIMUM_VALUE,
    "TNEA_NORMALISATION": NORMALISATION_VALUE,
    "TNEA_INTER_SE_MERIT": MERIT_VALUE,
}


@dataclass
class TneaWorld:
    """The synthetic TNEA reference data every prediction test starts from."""

    system: AdmissionSystem
    examination: Examination
    document: SourceDocument
    category: CategoryCode
    branch: BranchTaxonomy
    college: College
    campus: Campus
    course: Course


# --- row builders -------------------------------------------------------------


def _category(
    session: Session,
    system: AdmissionSystem,
    *,
    code: str,
    label: str | None = None,
    aliases: tuple[str, ...] = (),
) -> CategoryCode:
    row = CategoryCode(
        admission_system_id=system.id,
        code=code,
        canonical_label=label or code,
        aliases=list(aliases),
        needs_verification=True,
    )
    session.add(row)
    session.flush()
    return row


def _campus(
    session: Session,
    college: College,
    *,
    code: str,
    name: str,
    district: str | None = None,
    state: str | None = None,
) -> Campus:
    row = Campus(
        college_id=college.id,
        code=code,
        name=name,
        district=district,
        state=state,
        is_synthetic=True,
    )
    session.add(row)
    session.flush()
    return row


def _round(
    session: Session,
    system: AdmissionSystem,
    document: SourceDocument,
    *,
    year: int,
    round_code: str,
    status: VerificationStatus = VerificationStatus.APPROVED,
) -> CounsellingRound:
    row = CounsellingRound(
        admission_system_id=system.id,
        examination_year=year,
        round_code=round_code,
        round_name=f"Test {round_code}",
        source_document_id=document.id,
        verification_status=status,
        verified_at=VERIFIED_AT if status in VERIFIED else None,
        is_synthetic=True,
        content_hash=uuid.uuid4().hex,
        raw_row={"fixture": True},
    )
    session.add(row)
    session.flush()
    return row


def _rule(
    session: Session,
    system: AdmissionSystem,
    document: SourceDocument,
    *,
    rule_code: str,
    value: dict[str, Any],
    year: int = 2025,
    status: VerificationStatus = VerificationStatus.PENDING_REVIEW,
    created_at: datetime = VERIFIED_AT,
    college: College | None = None,
    course: Course | None = None,
) -> EligibilityRule:
    row = EligibilityRule(
        admission_system_id=system.id,
        examination_year=year,
        college_id=college.id if college is not None else None,
        course_id=course.id if course is not None else None,
        rule_code=rule_code,
        description=f"Test rule {rule_code}",
        rule_value=value,
        source_document_id=document.id,
        source_page="9",
        extraction_method=ExtractionMethod.MANUAL,
        verification_status=status,
        verified_at=VERIFIED_AT if status in VERIFIED else None,
        is_synthetic=True,
        created_at=created_at,
        content_hash=uuid.uuid4().hex,
        raw_row={"fixture": True},
    )
    session.add(row)
    session.flush()
    return row


def _seed_rules(
    session: Session,
    system: AdmissionSystem,
    document: SourceDocument,
    *,
    year: int = 2025,
    status: VerificationStatus = VerificationStatus.PENDING_REVIEW,
    created_at: datetime = VERIFIED_AT,
) -> dict[str, EligibilityRule]:
    return {
        rule_code: _rule(
            session,
            system,
            document,
            rule_code=rule_code,
            value=value,
            year=year,
            status=status,
            created_at=created_at,
        )
        for rule_code, value in RULE_VALUES.items()
    }


def _record(
    session: Session,
    world: TneaWorld,
    *,
    college: College | None = None,
    course: Course | None = None,
    campus: Campus | None = None,
    category_code: str = "OC",
    quota: str = "GQ",
    year: int = 2025,
    round_code: str = "ROUND_3",
    closing: str = "160",
    opening: str | None = None,
    status: VerificationStatus = VerificationStatus.APPROVED,
    metric: MetricType = MetricType.TNEA_CUTOFF_MARK,
    source_document: SourceDocument | None = None,
    counselling_round_id: uuid.UUID | None = None,
) -> AdmissionRecord:
    target_college = college or world.college
    target_course = course or world.course
    document = source_document or world.document
    key = AdmissionRecordKey(
        admission_system=world.system.code,
        examination=world.examination.code,
        examination_year=year,
        round_code=round_code,
        quota_code=quota,
        category_code=category_code,
        college=target_college.code,
        course=target_course.code,
        metric_type=metric.value,
    )
    closing_value = Decimal(closing) if closing is not None else None
    opening_value = Decimal(opening) if opening is not None else None
    row = AdmissionRecord(
        admission_system_id=world.system.id,
        examination_id=world.examination.id,
        examination_year=year,
        college_id=target_college.id,
        campus_id=campus.id if campus is not None else target_course.campus_id,
        course_id=target_course.id,
        counselling_round_id=counselling_round_id,
        round_code=round_code,
        round_raw_label=round_code,
        quota_code=quota,
        quota_raw_label=quota,
        category_code=category_code,
        category_raw_label=category_code,
        metric_type=metric,
        opening_value=opening_value,
        closing_value=closing_value,
        source_document_id=document.id,
        source_page="Table 1",
        extraction_method=ExtractionMethod.MANUAL,
        verification_status=status,
        verified_at=VERIFIED_AT if status in VERIFIED else None,
        natural_key_hash=natural_key_hash(key),
        content_hash=content_hash(
            key,
            opening_value=opening_value,
            closing_value=closing_value,
            seat_count=None,
        ),
        is_synthetic=True,
        raw_row={"fixture": True},
    )
    session.add(row)
    session.flush()
    return row


def _fee(
    session: Session,
    world: TneaWorld,
    *,
    college: College | None = None,
    course: Course | None = None,
    campus: Campus | None = None,
    admission_system: AdmissionSystem | None = None,
    amount: str = "85000",
    year: int = 2025,
    status: VerificationStatus = VerificationStatus.APPROVED,
    fee_type: FeeType = FeeType.TUITION,
    college_wide: bool = False,
) -> FeeStructure:
    row = FeeStructure(
        college_id=(college or world.college).id,
        campus_id=campus.id if campus is not None else None,
        course_id=None if college_wide else (course or world.course).id,
        admission_system_id=admission_system.id if admission_system is not None else None,
        academic_year=year,
        fee_type=fee_type,
        amount=Decimal(amount),
        currency="INR",
        source_document_id=world.document.id,
        extraction_method=ExtractionMethod.MANUAL,
        verification_status=status,
        is_synthetic=True,
        raw_row={"fixture": True},
    )
    row.content_hash = compute_content_hash(row)
    session.add(row)
    session.flush()
    return row


def _make_real(session: Session, *rows: Any) -> None:
    """Flag fixture rows as real data; their obviously fake content stays."""
    for row in rows:
        row.is_synthetic = False
    session.flush()


# --- fixtures -----------------------------------------------------------------


@pytest.fixture
def world(db_session: Session, factory: DataFactory) -> TneaWorld:
    """One synthetic TNEA system with rules, categories, rounds and a college."""
    system = factory.admission_system(code="TNEA", name="Tamil Nadu Engineering Admissions")
    examination = factory.examination(system, code="TNEA", name="TNEA Merit")
    document = factory.source_document(url="https://tneaonline.example.test/docs/test-cutoffs.pdf")
    category = _category(
        db_session,
        system,
        code="OC",
        label="Open Competition",
        aliases=("General",),
    )
    _category(db_session, system, code="BC", label="Backward Class", aliases=("BC",))
    branch = factory.branch(code="CSE", name="Computer Science and Engineering")
    college = factory.college(
        code="TIT",
        name="Test Institute of Technology",
        ownership="government",
    )
    campus = _campus(
        db_session,
        college,
        code="TIT-MAIN",
        name="Test Institute Main Campus",
        district="Chennai",
        state="Tamil Nadu",
    )
    course = factory.course(
        college,
        campus=campus,
        admission_system=system,
        branch=branch,
        code="CSE",
        name="B.E. Computer Science",
    )
    for year in (2023, 2024, 2025):
        for round_code in ("ROUND_2", "ROUND_3"):
            _round(db_session, system, document, year=year, round_code=round_code)
    _seed_rules(db_session, system, document)
    return TneaWorld(
        system=system,
        examination=examination,
        document=document,
        category=category,
        branch=branch,
        college=college,
        campus=campus,
        course=course,
    )


def _answers(**overrides: Any) -> dict[str, Any]:
    """Valid TNEA answers: cutoff 90 + 40 + 40 = 170."""
    answers: dict[str, Any] = {
        "maths_marks": 90,
        "physics_marks": 80,
        "chemistry_marks": 80,
        "board_marks_12th": 500,
        "board": "Tamil Nadu State Board",
        "exam_year": 2025,
        "category": "OC",
        "nativity_eligibility": True,
        "preferred_districts": [],
        "preferred_branches": [],
        "college_type_preference": [],
        "annual_budget": None,
    }
    answers.update(overrides)
    return answers


def _post(
    client: TestClient,
    *,
    pathway_id: str = "tnea",
    answers: dict[str, Any] | None = None,
    **answer_overrides: Any,
) -> Any:
    payload = {
        "pathway_id": pathway_id,
        "answers": answers if answers is not None else _answers(**answer_overrides),
    }
    return client.post(API, json=payload)


def _problem(response: Any, status: int = 422) -> dict[str, Any]:
    assert response.status_code == status, response.text
    assert response.headers["content-type"] == "application/problem+json"
    body: dict[str, Any] = response.json()
    return body


def _only_result(body: dict[str, Any]) -> dict[str, Any]:
    results = body["results"]
    assert len(results) == 1, results
    return cast(dict[str, Any], results[0])


# --- happy path ---------------------------------------------------------------


def test_three_years_give_expected_band_margin_and_sources(
    client: TestClient, db_session: Session, world: TneaWorld
) -> None:
    for year, closing in ((2025, "160"), (2024, "155"), (2023, "150")):
        _record(db_session, world, year=year, closing=closing)
    _fee(db_session, world, amount="85000")

    response = _post(client)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["methodology_version"] == "2026.1-provisional"
    assert Decimal(body["cutoff"]) == Decimal(170)
    assert body["eligibility"]["eligible"] is True
    assert body["coverage_notice"] is None
    assert body["hidden_count"] == 0
    assert body["not_enough_data"] == []

    item = _only_result(body)
    assert item["band"] == "likely"
    assert Decimal(item["margin"]) == Decimal(10)
    assert item["margin_unit"] == "points"
    assert item["quota_code"] == "GQ"
    assert item["category_code"] == "OC"
    assert item["fee"]["amount"] == "85000.00"
    assert item["fee"]["academic_year"] == 2025
    assert "fee_not_available" not in item["data_quality_flags"]

    used = item["records_used"]
    assert [row["year"] for row in used] == [2025, 2024, 2023]
    for row in used:
        assert row["round"] == "ROUND_3"
        assert row["quota"] == "GQ"
        assert row["category"] == "OC"
        assert row["metric_type"] == "TNEA_CUTOFF_MARK"
        assert row["source_url"] == world.document.url
        assert row["source_page"] == "Table 1"
        assert row["verified_at"] is not None
    assert [Decimal(row["closing_value"]) for row in used] == [
        Decimal(160),
        Decimal(155),
        Decimal(150),
    ]


def test_board_marks_12th_is_accepted_but_not_used(
    client: TestClient, db_session: Session, world: TneaWorld
) -> None:
    _record(db_session, world, year=2025, closing="160")

    first = _post(client, board_marks_12th=400)
    second = _post(client, board_marks_12th=599)

    assert first.status_code == second.status_code == 200
    first_body, second_body = first.json(), second.json()
    assert first_body["cutoff"] == second_body["cutoff"]
    first_body.pop("created_at")
    second_body.pop("created_at")
    assert first_body == second_body


# --- single year, volatility, hidden ------------------------------------------


def test_one_year_is_capped_at_possible_with_limited_data(
    client: TestClient, db_session: Session, world: TneaWorld
) -> None:
    _record(db_session, world, year=2025, closing="160")

    item = _only_result(_post(client).json())

    assert item["band"] == "possible"
    assert Decimal(item["margin"]) == Decimal(10)
    assert "limited_data" in item["data_quality_flags"]


def test_volatile_years_are_flagged_without_changing_the_band(
    client: TestClient, db_session: Session, world: TneaWorld
) -> None:
    _record(db_session, world, year=2025, closing="160")
    _record(db_session, world, year=2023, closing="120")

    item = _only_result(_post(client).json())

    assert item["band"] == "likely"
    assert "volatile_years" in item["data_quality_flags"]


def test_hidden_items_are_excluded_and_counted(
    client: TestClient, db_session: Session, world: TneaWorld
) -> None:
    _record(db_session, world, year=2025, closing="160")

    # 25 + 50 + 50 = 125, a margin of -35: beyond the ambitious limit, while the
    # PCM average (75) still clears the OC minimum.
    body = _post(client, maths_marks=25, physics_marks=100, chemistry_marks=100).json()

    assert body["results"] == []
    assert body["hidden_count"] == 1
    assert any("beyond the Ambitious limit" in notice for notice in body["notices"])
    assert not any("No comparable verified" in notice for notice in body["notices"])


def test_no_records_gives_the_no_comparable_notice(client: TestClient, world: TneaWorld) -> None:
    body = _post(client).json()

    assert body["results"] == []
    assert body["hidden_count"] == 0
    assert any("No comparable verified" in notice for notice in body["notices"])


# --- comparability ------------------------------------------------------------


def test_only_verified_records_are_used(
    client: TestClient, db_session: Session, world: TneaWorld
) -> None:
    _record(db_session, world, year=2025, closing="160", status=VerificationStatus.APPROVED)
    _record(
        db_session,
        world,
        year=2024,
        closing="150",
        status=VerificationStatus.AUTO_VERIFIED,
    )
    ignored = {
        2025: "200",
        2024: "210",
        2023: "220",
    }
    statuses = (
        VerificationStatus.PENDING_REVIEW,
        VerificationStatus.REJECTED,
        VerificationStatus.SUPERSEDED,
    )
    for (year, closing), status in zip(ignored.items(), statuses, strict=True):
        _record(db_session, world, year=year, closing=closing, status=status)

    item = _only_result(_post(client).json())

    used_closings = {Decimal(row["closing_value"]) for row in item["records_used"]}
    assert used_closings == {Decimal(160), Decimal(150)}
    assert [row["year"] for row in item["records_used"]] == [2025, 2024]
    reference_closings = {Decimal(row["closing_value"]) for row in item["reference_records"]}
    assert reference_closings.isdisjoint({Decimal(200), Decimal(210), Decimal(220)})


def test_tier_three_source_records_are_never_used(
    client: TestClient,
    db_session: Session,
    world: TneaWorld,
    factory: DataFactory,
) -> None:
    _record(db_session, world, year=2025, closing="160")
    tier_three = factory.data_source(domain="tier-three-predictions.example.test")
    tier_three.reliability_tier = 3
    db_session.flush()
    tier_three_document = factory.source_document(data_source=tier_three)
    _record(
        db_session,
        world,
        year=2024,
        closing="200",
        source_document=tier_three_document,
    )

    item = _only_result(_post(client).json())

    assert [Decimal(row["closing_value"]) for row in item["records_used"]] == [Decimal(160)]
    assert all(Decimal(row["closing_value"]) != Decimal(200) for row in item["reference_records"])


def test_inactive_source_records_are_never_used(
    client: TestClient,
    db_session: Session,
    world: TneaWorld,
    factory: DataFactory,
) -> None:
    _record(db_session, world, year=2025, closing="160")
    inactive = factory.data_source(domain="inactive-predictions.example.test")
    inactive.is_active = False
    db_session.flush()
    inactive_document = factory.source_document(data_source=inactive)
    _record(
        db_session,
        world,
        year=2024,
        closing="200",
        source_document=inactive_document,
    )

    item = _only_result(_post(client).json())

    shown = item["records_used"] + item["reference_records"]
    assert all(Decimal(row["closing_value"]) != Decimal(200) for row in shown)


def test_final_round_is_primary_and_earlier_rounds_are_reference(
    client: TestClient, db_session: Session, world: TneaWorld
) -> None:
    _record(db_session, world, year=2025, round_code="ROUND_3", closing="160")
    _record(db_session, world, year=2025, round_code="ROUND_2", closing="190")
    _record(db_session, world, year=2024, round_code="ROUND_3", closing="150")

    item = _only_result(_post(client).json())

    assert {row["round"] for row in item["records_used"]} == {"ROUND_3"}
    assert [Decimal(row["closing_value"]) for row in item["records_used"]] == [
        Decimal(160),
        Decimal(150),
    ]
    reference = item["reference_records"]
    assert [(row["year"], row["round"], Decimal(row["closing_value"])) for row in reference] == [
        (2025, "ROUND_2", Decimal(190))
    ]


def test_duplicate_final_round_rows_are_merged_into_reference_records(
    client: TestClient, db_session: Session, world: TneaWorld
) -> None:
    first = _record(db_session, world, year=2025, round_code="ROUND_3", closing="160")
    second = _record(db_session, world, year=2025, round_code="ROUND_3", closing="170")
    _record(db_session, world, year=2024, round_code="ROUND_3", closing="150")

    item = _only_result(_post(client).json())

    # 2025 conflicts, so it is excluded from the bands but kept as reference,
    # de-duplicated by id and sorted together with the earlier-round rows.
    assert [row["year"] for row in item["records_used"]] == [2024]
    reference_ids = [row["record_id"] for row in item["reference_records"]]
    assert reference_ids == sorted([str(first.id), str(second.id)], reverse=True)
    assert len(reference_ids) == len(set(reference_ids))
    assert {Decimal(row["closing_value"]) for row in item["reference_records"]} == {
        Decimal(160),
        Decimal(170),
    }


def test_group_with_only_earlier_rounds_is_not_banded(
    client: TestClient, db_session: Session, world: TneaWorld
) -> None:
    _record(db_session, world, year=2025, round_code="ROUND_2", closing="180")

    body = _post(client).json()

    assert body["results"] == []
    assert len(body["not_enough_data"]) == 1
    # A fully unbanded group still feeds the missing-final-round notice.
    assert any("No verified final-round record" in notice for notice in body["notices"])
    assert any("2025" in notice for notice in body["notices"])
    entry = body["not_enough_data"][0]
    assert entry["reason_code"] == "no_final_round_record"
    assert entry["quota_code"] == "GQ"
    assert "ROUND_3" in entry["reason"]
    # The available context is shown, not just the failure.
    assert entry["metric_type"] == "TNEA_CUTOFF_MARK"
    assert entry["years_found"] == [2025]
    assert entry["rounds_found"] == ["ROUND_2"]
    assert entry["source_urls"] == [world.document.url]


def test_pending_round_is_never_the_final_round(
    client: TestClient, db_session: Session, world: TneaWorld
) -> None:
    _round(
        db_session,
        world.system,
        world.document,
        year=2025,
        round_code="ROUND_4",
        status=VerificationStatus.PENDING_REVIEW,
    )
    _record(db_session, world, year=2025, round_code="ROUND_4", closing="100")
    _record(db_session, world, year=2025, round_code="ROUND_3", closing="160")

    item = _only_result(_post(client).json())

    assert [row["round"] for row in item["records_used"]] == ["ROUND_3"]
    assert Decimal(item["records_used"][0]["closing_value"]) == Decimal(160)


def test_record_matches_the_final_round_by_id_before_round_code(
    client: TestClient, db_session: Session, world: TneaWorld
) -> None:
    _round(
        db_session,
        world.system,
        world.document,
        year=2025,
        round_code="ROUND_4",
        status=VerificationStatus.PENDING_REVIEW,
    )
    verified_final = _round(
        db_session,
        world.system,
        world.document,
        year=2025,
        round_code="ROUND_3",
    )
    # The record's own code is the unverified round, but it is linked to the
    # verified final round, so the link decides.
    _record(
        db_session,
        world,
        year=2025,
        round_code="ROUND_4",
        closing="160",
        counselling_round_id=verified_final.id,
    )

    item = _only_result(_post(client).json())

    assert [row["round"] for row in item["records_used"]] == ["ROUND_4"]


def test_a_year_without_a_verified_final_round_is_flagged_not_dropped(
    client: TestClient, db_session: Session, world: TneaWorld
) -> None:
    _record(db_session, world, year=2025, closing="160")
    # 2022 has a record but no counselling round rows at all.
    _record(db_session, world, year=2022, closing="150")

    body = _post(client).json()

    item = _only_result(body)
    assert "coverage_gap" in item["data_quality_flags"]
    assert any("2022" in notice for notice in body["notices"])


def test_conflicting_final_round_records_are_listed_with_a_conflict_reason(
    client: TestClient, db_session: Session, world: TneaWorld
) -> None:
    _record(db_session, world, year=2025, closing="160")
    _record(db_session, world, year=2025, closing="170")

    body = _post(client).json()

    assert body["results"] == []
    entry = body["not_enough_data"][0]
    assert entry["reason_code"] == "data_conflict"
    assert entry["years_found"] == [2025]
    assert entry["metric_type"] == "TNEA_CUTOFF_MARK"
    assert "disagree" in entry["reason"]


def test_quota_groups_are_never_merged(
    client: TestClient, db_session: Session, world: TneaWorld
) -> None:
    _record(db_session, world, quota="GQ", year=2025, closing="160")
    _record(db_session, world, quota="SQ", year=2025, closing="120")
    # A different category must not leak into an OC request.
    _record(db_session, world, category_code="BC", quota="GQ", year=2025, closing="100")

    body = _post(client).json()

    items = body["results"]
    assert len(items) == 2
    by_quota = {item["quota_code"]: item for item in items}
    assert set(by_quota) == {"GQ", "SQ"}
    assert Decimal(by_quota["GQ"]["records_used"][0]["closing_value"]) == Decimal(160)
    assert Decimal(by_quota["SQ"]["records_used"][0]["closing_value"]) == Decimal(120)
    assert all(item["category_code"] == "OC" for item in items)


def test_category_alias_resolves_to_the_canonical_code(
    client: TestClient, db_session: Session, world: TneaWorld
) -> None:
    _record(db_session, world, year=2025, closing="160")

    body = _post(client, category="general").json()

    item = _only_result(body)
    assert item["category_code"] == "OC"


# --- preferences and fees -----------------------------------------------------


def _second_college(
    session: Session, factory: DataFactory, world: TneaWorld
) -> tuple[College, Campus, Course]:
    college = factory.college(code="TSC", name="Test Southern College", ownership="private")
    campus = _campus(
        session,
        college,
        code="TSC-MAIN",
        name="Test Southern Campus",
        district="Madurai",
        state="Tamil Nadu",
    )
    branch = factory.branch(code="ECE", name="Electronics and Communication Engineering")
    course = factory.course(
        college,
        campus=campus,
        admission_system=world.system,
        branch=branch,
        code="ECE",
        name="B.E. Electronics",
    )
    return college, campus, course


def _two_college_world(
    session: Session, factory: DataFactory, world: TneaWorld
) -> tuple[College, Campus, Course]:
    other_college, other_campus, other_course = _second_college(session, factory, world)
    _record(session, world, college=world.college, course=world.course, year=2025, closing="160")
    _record(
        session,
        world,
        college=other_college,
        course=other_course,
        campus=other_campus,
        year=2025,
        closing="140",
    )
    return other_college, other_campus, other_course


def test_branch_filter(
    client: TestClient, db_session: Session, factory: DataFactory, world: TneaWorld
) -> None:
    _two_college_world(db_session, factory, world)

    body = _post(client, preferred_branches=["CSE"]).json()

    item = _only_result(body)
    assert item["course"]["id"] == str(world.course.id)
    assert "branch:CSE" in item["matched_preferences"]


def test_district_filter(
    client: TestClient, db_session: Session, factory: DataFactory, world: TneaWorld
) -> None:
    _two_college_world(db_session, factory, world)

    body = _post(client, preferred_districts=["Madurai"]).json()

    item = _only_result(body)
    assert item["college"]["city"] is None
    assert item["campus"]["state"] == "Tamil Nadu"
    assert "district:Madurai" in item["matched_preferences"]


def test_college_type_filter(
    client: TestClient, db_session: Session, factory: DataFactory, world: TneaWorld
) -> None:
    _two_college_world(db_session, factory, world)

    body = _post(client, college_type_preference=["government"]).json()

    item = _only_result(body)
    assert item["college"]["ownership"] == "government"
    assert "college_type:government" in item["matched_preferences"]


def test_budget_filter_keeps_items_without_a_fee(
    client: TestClient, db_session: Session, factory: DataFactory, world: TneaWorld
) -> None:
    other_college, _other_campus, other_course = _two_college_world(db_session, factory, world)
    _fee(db_session, world, college=other_college, course=other_course, amount="200000")
    # world.course deliberately has no fee row.

    body = _post(client, annual_budget=100000).json()

    item = _only_result(body)
    assert item["course"]["id"] == str(world.course.id)
    assert item["fee"]["amount"] is None
    assert item["fee"]["note"] == "Fee not available"
    assert "fee_not_available" in item["data_quality_flags"]


def test_latest_verified_tuition_fee_is_used(
    client: TestClient, db_session: Session, world: TneaWorld
) -> None:
    _record(db_session, world, year=2025, closing="160")
    _fee(db_session, world, amount="50000", year=2024)
    _fee(db_session, world, amount="75000", year=2025)
    _fee(
        db_session,
        world,
        amount="90000",
        year=2026,
        status=VerificationStatus.PENDING_REVIEW,
    )

    item = _only_result(_post(client).json())

    assert item["fee"]["amount"] == "75000.00"
    assert item["fee"]["academic_year"] == 2025


def test_fee_from_another_admission_system_is_ignored(
    client: TestClient, db_session: Session, factory: DataFactory, world: TneaWorld
) -> None:
    _record(db_session, world, year=2025, closing="160")
    other_system = factory.admission_system(code="OTHER")
    _fee(db_session, world, amount="10000", year=2026, admission_system=other_system)
    _fee(db_session, world, amount="75000", year=2025)

    item = _only_result(_post(client).json())

    assert item["fee"]["amount"] == "75000.00"


def test_same_campus_fee_is_preferred_over_the_college_wide_fee(
    client: TestClient, db_session: Session, world: TneaWorld
) -> None:
    _record(db_session, world, year=2025, closing="160")
    _fee(db_session, world, amount="50000", year=2025, college_wide=True)
    _fee(db_session, world, campus=world.campus, amount="80000", year=2025)

    item = _only_result(_post(client).json())

    assert item["fee"]["amount"] == "80000.00"


def test_courses_without_records_are_listed_as_not_enough_data(
    client: TestClient, db_session: Session, factory: DataFactory, world: TneaWorld
) -> None:
    empty_course = factory.course(
        world.college,
        campus=world.campus,
        admission_system=world.system,
        branch=factory.branch(code="MECH", name="Mechanical Engineering"),
        code="MECH",
        name="B.E. Mechanical",
    )
    _record(db_session, world, year=2025, closing="160")

    body = _post(client).json()

    assert len(body["results"]) == 1
    unbanded = body["not_enough_data"]
    assert len(unbanded) == 1
    assert unbanded[0]["course"]["id"] == str(empty_course.id)
    assert unbanded[0]["reason_code"] == "no_comparable_records"


def test_courses_without_records_honour_preferences(
    client: TestClient, db_session: Session, factory: DataFactory, world: TneaWorld
) -> None:
    empty_course = factory.course(
        world.college,
        campus=world.campus,
        admission_system=world.system,
        branch=factory.branch(code="MECH", name="Mechanical Engineering"),
        code="MECH",
        name="B.E. Mechanical",
    )
    _record(db_session, world, year=2025, closing="160")

    body = _post(client, preferred_branches=["CSE"]).json()

    listed = {entry["course"]["id"] for entry in body["not_enough_data"]}
    assert str(empty_course.id) not in listed


def test_preferences_removing_every_group_give_a_preference_notice(
    client: TestClient, db_session: Session, world: TneaWorld
) -> None:
    _record(db_session, world, year=2025, closing="160")

    body = _post(client, preferred_branches=["NO-SUCH-BRANCH"]).json()

    assert body["results"] == []
    assert body["not_enough_data"] == []
    assert any("No courses match your preferences" in notice for notice in body["notices"])
    assert not any("No comparable verified" in notice for notice in body["notices"])


# --- synthetic visibility in production ---------------------------------------


def _production_client(client_factory: Callable[..., TestClient]) -> TestClient:
    return client_factory(env=Environment.PRODUCTION, supabase_jwt_secret=None)


def _make_rules_real(db_session: Session) -> None:
    """Production hides synthetic rules, so the visibility tests use real ones."""
    rules = db_session.execute(select(EligibilityRule)).scalars().all()
    _make_real(db_session, *rules)


def test_synthetic_counselling_rounds_are_hidden_from_public_predictions_in_production(
    client: TestClient,
    client_factory: Callable[..., TestClient],
    db_session: Session,
    world: TneaWorld,
) -> None:
    record = _record(db_session, world, year=2025, closing="160")
    _make_real(db_session, record)
    _make_rules_real(db_session)

    assert len(_post(client).json()["results"]) == 1

    production = _post(_production_client(client_factory)).json()

    # The only round for 2025 is synthetic, so production finds no final round.
    assert production["results"] == []
    assert [entry["reason_code"] for entry in production["not_enough_data"]] == [
        "no_final_round_record"
    ]


@pytest.mark.parametrize(
    ("course_real", "college_real", "campus_real"),
    [
        pytest.param(False, False, False, id="synthetic-course"),
        pytest.param(True, False, False, id="synthetic-college"),
        pytest.param(True, True, False, id="synthetic-campus"),
        pytest.param(True, True, True, id="all-real"),
    ],
)
def test_synthetic_courses_colleges_and_campuses_are_hidden_from_not_enough_data(
    client: TestClient,
    client_factory: Callable[..., TestClient],
    db_session: Session,
    factory: DataFactory,
    world: TneaWorld,
    course_real: bool,
    college_real: bool,
    campus_real: bool,
) -> None:
    empty_course = factory.course(
        world.college,
        campus=world.campus,
        admission_system=world.system,
        branch=factory.branch(code="MECH", name="Mechanical Engineering"),
        code="MECH",
        name="B.E. Mechanical",
    )
    record = _record(db_session, world, year=2025, closing="160")
    _make_real(db_session, record)
    _make_rules_real(db_session)
    if course_real:
        _make_real(db_session, empty_course)
    if college_real:
        _make_real(db_session, world.college)
    if campus_real:
        _make_real(db_session, world.campus)

    development_ids = {entry["course"]["id"] for entry in _post(client).json()["not_enough_data"]}
    assert str(empty_course.id) in development_ids

    production_ids = {
        entry["course"]["id"]
        for entry in _post(_production_client(client_factory)).json()["not_enough_data"]
    }
    if course_real and college_real and campus_real:
        assert str(empty_course.id) in production_ids
    else:
        assert str(empty_course.id) not in production_ids


# --- rule confirmation --------------------------------------------------------


def test_rule_not_confirmed_is_visible_top_level_and_per_item(
    client: TestClient, db_session: Session, world: TneaWorld
) -> None:
    _record(db_session, world, year=2025, closing="160")

    body = _post(client).json()

    assert body["rule_not_confirmed"] is True
    item = _only_result(body)
    assert item["rule_not_confirmed"] is True
    assert "rule_not_confirmed" in item["data_quality_flags"]


def test_confirmed_rules_keep_the_flag_while_rounding_is_unconfirmed(
    client: TestClient, db_session: Session, world: TneaWorld
) -> None:
    _record(db_session, world, year=2025, closing="160")
    _seed_rules(
        db_session,
        world.system,
        world.document,
        status=VerificationStatus.AUTO_VERIFIED,
        created_at=datetime(2026, 2, 1, tzinfo=UTC),
    )

    body = _post(client).json()

    # Every stored rule is confirmed, but the official rounding rule is not:
    # the fixture formula has a free-text rounding note, not a confirmed flag.
    assert body["rounding_confirmed"] is False
    assert body["rule_not_confirmed"] is True
    item = _only_result(body)
    assert item["rule_not_confirmed"] is True
    assert "rule_not_confirmed" in item["data_quality_flags"]


def test_confirmed_rules_and_rounding_clear_the_flag(
    client: TestClient, db_session: Session, world: TneaWorld
) -> None:
    _record(db_session, world, year=2025, closing="160")
    _seed_rules(
        db_session,
        world.system,
        world.document,
        status=VerificationStatus.AUTO_VERIFIED,
        created_at=datetime(2026, 2, 1, tzinfo=UTC),
    )
    _rule(
        db_session,
        world.system,
        world.document,
        rule_code="TNEA_CUTOFF_FORMULA",
        value={**FORMULA_VALUE, "rounding_confirmed": True},
        status=VerificationStatus.AUTO_VERIFIED,
        created_at=datetime(2026, 3, 1, tzinfo=UTC),
    )

    body = _post(client).json()

    assert body["rounding_confirmed"] is True
    assert body["rule_not_confirmed"] is False
    item = _only_result(body)
    assert item["rule_not_confirmed"] is False
    assert "rule_not_confirmed" not in item["data_quality_flags"]


@pytest.mark.parametrize("status", [VerificationStatus.REJECTED, VerificationStatus.SUPERSEDED])
def test_rejected_or_superseded_newer_rule_version_is_ignored(
    client: TestClient,
    db_session: Session,
    world: TneaWorld,
    status: VerificationStatus,
) -> None:
    _rule(
        db_session,
        world.system,
        world.document,
        rule_code="TNEA_CUTOFF_FORMULA",
        value={**FORMULA_VALUE, "weights": {"mathematics": 2, "physics": 0.5, "chemistry": 0.5}},
        status=status,
        created_at=datetime(2026, 3, 1, tzinfo=UTC),
    )

    body = _post(client).json()

    assert Decimal(body["cutoff"]) == Decimal(170)


def test_course_scoped_rule_does_not_shadow_the_system_rule(
    client: TestClient, db_session: Session, world: TneaWorld
) -> None:
    _rule(
        db_session,
        world.system,
        world.document,
        rule_code="TNEA_CUTOFF_FORMULA",
        value={**FORMULA_VALUE, "weights": {"mathematics": 2, "physics": 0.5, "chemistry": 0.5}},
        status=VerificationStatus.APPROVED,
        created_at=datetime(2026, 3, 1, tzinfo=UTC),
        course=world.course,
    )

    body = _post(client).json()

    assert Decimal(body["cutoff"]) == Decimal(170)


def test_synthetic_rules_are_hidden_in_production(
    client_factory: Callable[..., TestClient], world: TneaWorld
) -> None:
    production_client = client_factory(env=Environment.PRODUCTION, supabase_jwt_secret=None)

    body = _problem(_post(production_client), status=422)

    assert body["type"] == "urn:admitiq:problem:tnea-rule-not-available"


def test_rule_sources_cutoff_display_and_methodology_url_are_returned(
    client: TestClient, db_session: Session, world: TneaWorld
) -> None:
    _record(db_session, world, year=2025, closing="160")

    body = _post(client).json()

    assert body["cutoff_display"] == "170.000"
    assert body["methodology_url"]
    assert body["normalisation"]["method"]
    assert body["normalisation"]["details"]
    assert len(body["rule_sources"]) == 4
    for source in body["rule_sources"]:
        assert source["source_url"] == world.document.url
        assert source["source_page"] == "9"
        assert source["confirmed"] is False


# --- 422 problems -------------------------------------------------------------


def test_unknown_pathway_is_not_supported_yet(client: TestClient) -> None:
    body = _problem(_post(client, pathway_id="does-not-exist"))

    assert body["type"] == "urn:admitiq:problem:not-supported-yet"
    assert "Unknown pathway" in body["detail"]


def test_unsupported_pathway_is_not_supported_yet(client: TestClient) -> None:
    body = _problem(_post(client, pathway_id="jee"))

    assert body["type"] == "urn:admitiq:problem:not-supported-yet"
    assert "TNEA" in body["detail"]


def test_unknown_category_is_rejected(client: TestClient, world: TneaWorld) -> None:
    body = _problem(_post(client, category="NOT-A-CATEGORY"))

    assert body["type"] == "urn:admitiq:problem:unknown-category"
    assert body["allowed"] == ["BC", "OC"]


@pytest.mark.parametrize(
    "category",
    [
        "Ex-servicemen",
        "EXS",
        "PwD",
        "PH",
        "Persons with benchmark disabilities",
        "Eminent sports person",
        "Sports quota",
    ],
)
def test_special_reservation_categories_are_not_supported_yet(
    client: TestClient, world: TneaWorld, category: str
) -> None:
    body = _problem(_post(client, category=category))

    assert body["type"] == "urn:admitiq:problem:not-supported-yet"
    assert "special reservation" in body["detail"].lower()


def test_missing_2024_rule_names_the_year_and_rule(client: TestClient, world: TneaWorld) -> None:
    body = _problem(_post(client, exam_year=2024))

    assert body["type"] == "urn:admitiq:problem:tnea-rule-not-available"
    assert "2024" in body["detail"]
    assert "TNEA_CUTOFF_FORMULA" in body["detail"]
    assert body["rule_code"] == "TNEA_CUTOFF_FORMULA"
    assert body["examination_year"] == 2024


@pytest.mark.parametrize("board", ["CBSE", "Karnataka State Board", "ICSE"])
def test_non_tamil_nadu_board_is_rejected(client: TestClient, world: TneaWorld, board: str) -> None:
    body = _problem(_post(client, board=board))

    assert body["type"] == "urn:admitiq:problem:tnea-normalisation-unsupported"
    assert "non-Tamil Nadu State Board" in body["detail"]


@pytest.mark.parametrize(
    "board", ["Tamil Nadu State Board", "TN State Board", "tamilnadu state board"]
)
def test_tamil_nadu_state_board_variants_are_accepted(
    client: TestClient, world: TneaWorld, board: str
) -> None:
    assert _post(client, board=board).status_code == 200


@pytest.mark.parametrize("marks", [101, -1, "not-a-number", True])
def test_invalid_marks_are_rejected(client: TestClient, world: TneaWorld, marks: Any) -> None:
    body = _problem(_post(client, maths_marks=marks))

    assert body["type"] == "urn:admitiq:problem:validation-error"
    assert any("maths_marks" in error["loc"] for error in body["errors"])


@pytest.mark.parametrize("field", ["board", "board_marks_12th"])
def test_missing_required_answer_is_rejected(
    client: TestClient, world: TneaWorld, field: str
) -> None:
    answers = _answers()
    del answers[field]

    body = _problem(_post(client, answers=answers))

    assert body["type"] == "urn:admitiq:problem:validation-error"
    assert any(error["loc"][-1] == field for error in body["errors"])


@pytest.mark.parametrize("exam_year", [2019, 2031])
def test_exam_year_is_bounded(client: TestClient, world: TneaWorld, exam_year: int) -> None:
    body = _problem(_post(client, exam_year=exam_year))

    assert body["type"] == "urn:admitiq:problem:validation-error"
    assert any(error["loc"][-1] == "exam_year" for error in body["errors"])


def test_preference_lists_are_bounded(client: TestClient, world: TneaWorld) -> None:
    body = _problem(_post(client, preferred_branches=[f"BR-{index}" for index in range(101)]))

    assert body["type"] == "urn:admitiq:problem:validation-error"
    assert any(error["loc"][-1] == "preferred_branches" for error in body["errors"])


def test_missing_tnea_system_returns_503(client: TestClient) -> None:
    body = _problem(_post(client), status=503)

    assert body["type"] == "urn:admitiq:problem:tnea-not-configured"


def test_invalid_rule_value_returns_422(
    client: TestClient, db_session: Session, world: TneaWorld
) -> None:
    _rule(
        db_session,
        world.system,
        world.document,
        rule_code="TNEA_CUTOFF_FORMULA",
        value={**FORMULA_VALUE, "weights": {"mathematics": 1.0, "physics": 0.5}},
        status=VerificationStatus.APPROVED,
        created_at=datetime(2026, 3, 1, tzinfo=UTC),
    )

    body = _problem(_post(client))

    assert body["type"] == "urn:admitiq:problem:tnea-rule-invalid"
    assert body["rule_code"] == "TNEA_CUTOFF_FORMULA"


def test_marks_outside_the_stored_rule_limit_return_422(
    client: TestClient, db_session: Session, world: TneaWorld
) -> None:
    _rule(
        db_session,
        world.system,
        world.document,
        rule_code="TNEA_CUTOFF_FORMULA",
        value={**FORMULA_VALUE, "normalised_subject_max": 50},
        status=VerificationStatus.APPROVED,
        created_at=datetime(2026, 3, 1, tzinfo=UTC),
    )

    body = _problem(_post(client))

    assert body["type"] == "urn:admitiq:problem:tnea-marks-invalid"
    assert set(body["fields"]) == {"mathematics", "physics", "chemistry"}


def test_invalid_stored_record_value_returns_422(
    client: TestClient, db_session: Session, world: TneaWorld
) -> None:
    _record(db_session, world, year=2025, closing="-1")

    body = _problem(_post(client))

    assert body["type"] == "urn:admitiq:problem:tnea-record-invalid"


def test_unknown_answer_key_is_rejected(client: TestClient, world: TneaWorld) -> None:
    body = _problem(_post(client, favourite_colour="blue"))

    assert body["type"] == "urn:admitiq:problem:validation-error"
    assert any(
        error["type"] == "extra_forbidden" and error["loc"][-1] == "favourite_colour"
        for error in body["errors"]
    )


# --- eligibility, determinism, guest access -----------------------------------


def test_ineligible_student_gets_200_with_eligibility_and_no_bands(
    client: TestClient, db_session: Session, world: TneaWorld
) -> None:
    _record(db_session, world, year=2025, closing="160")

    # PCM average 40 is below the OC minimum of 45.
    response = _post(client, maths_marks=40, physics_marks=40, chemistry_marks=40)

    assert response.status_code == 200
    body = response.json()
    assert body["results"] == []
    assert body["not_enough_data"] == []
    eligibility = body["eligibility"]
    assert eligibility["eligible"] is False
    assert Decimal(eligibility["required_minimum"]) == Decimal(45)
    assert Decimal(eligibility["pcm_average"]) == Decimal(40)


def test_nativity_false_is_a_notice_not_an_error(
    client: TestClient, db_session: Session, world: TneaWorld
) -> None:
    _record(db_session, world, year=2025, closing="160")

    response = _post(client, nativity_eligibility=False)

    assert response.status_code == 200
    body = response.json()
    assert any("nativity" in notice.lower() for notice in body["notices"])


def test_identical_requests_are_deterministic(
    client: TestClient, db_session: Session, world: TneaWorld
) -> None:
    _record(db_session, world, year=2025, closing="160")
    _record(db_session, world, year=2024, closing="150")

    first = _post(client).json()
    second = _post(client).json()

    first.pop("created_at")
    second.pop("created_at")
    assert first == second


def test_guest_can_predict_without_a_token(
    client: TestClient, db_session: Session, world: TneaWorld
) -> None:
    _record(db_session, world, year=2025, closing="160")

    response = client.post(API, json={"pathway_id": "tnea", "answers": _answers()})

    assert "authorization" not in {header.lower() for header in response.request.headers}
    assert response.status_code == 200
