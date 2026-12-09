"""Eligibility-rule listing, admin create/version/decision and audit behaviour."""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AdminAuditLog, EligibilityRule, VerificationLog
from app.db.models.enums import VerificationAction, VerificationStatus
from tests.factories import DataFactory

API = "/api/v1/eligibility-rules"
ADMIN = "/api/v1/admin/eligibility-rules"


def test_public_eligibility_list_shows_only_verified_rows(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    system = factory.admission_system()
    approved = factory.eligibility_rule(system, verification_status=VerificationStatus.APPROVED)
    factory.eligibility_rule(system, verification_status=VerificationStatus.PENDING_REVIEW)
    factory.eligibility_rule(system, verification_status=VerificationStatus.REJECTED)
    factory.eligibility_rule(system, verification_status=VerificationStatus.SUPERSEDED)

    public = client.get(API)
    assert public.status_code == 200
    assert public.headers["X-Total-Count"] == "1"
    assert [row["id"] for row in public.json()] == [str(approved.id)]

    admin = client.get(ADMIN, headers=admin_headers)
    assert admin.headers["X-Total-Count"] == "4"


def test_public_eligibility_filters_and_pagination(
    client: TestClient, factory: DataFactory
) -> None:
    system = factory.admission_system(code="TNEA")
    other_system = factory.admission_system(code="NEET")
    college = factory.college()
    course = factory.course(college)
    document = factory.source_document()
    target = factory.eligibility_rule(
        system,
        source_document=document,
        college=college,
        course=course,
        examination_year=2025,
        rule_code="MIN_MARKS",
        verification_status=VerificationStatus.APPROVED,
    )
    factory.eligibility_rule(
        other_system,
        source_document=document,
        examination_year=2024,
        rule_code="NATIVITY",
        verification_status=VerificationStatus.APPROVED,
    )

    cases = {
        "system": ({"admission_system": "TNEA"}, {target.id}),
        "year": ({"examination_year": 2024}, None),
        "college": ({"college_id": str(college.id)}, {target.id}),
        "course": ({"course_id": str(course.id)}, {target.id}),
        "rule": ({"rule_code": "NATIVITY"}, None),
    }
    for label, (params, expected) in cases.items():
        response = client.get(API, params=params)
        assert response.status_code == 200, label
        ids = {uuid.UUID(row["id"]) for row in response.json()}
        if expected is None:
            assert len(ids) == 1, label
        else:
            assert ids == expected, label

    page = client.get(API, params={"limit": 1, "offset": 1})
    assert page.headers["X-Total-Count"] == "2"
    assert len(page.json()) == 1


def test_admin_eligibility_permissions(
    client: TestClient,
    factory: DataFactory,
    admin_headers: dict[str, str],
    reviewer_headers: dict[str, str],
    student_headers: dict[str, str],
) -> None:
    system = factory.admission_system()
    rule = factory.eligibility_rule(system)
    document = factory.source_document()
    payload = {
        "admission_system_id": str(system.id),
        "examination_year": 2025,
        "rule_code": "PERM",
        "source_document_id": str(document.id),
    }

    assert client.get(ADMIN).status_code == 401
    assert client.get(ADMIN, headers=student_headers).status_code == 403
    assert client.get(ADMIN, headers=reviewer_headers).status_code == 200
    assert client.post(ADMIN, json=payload, headers=reviewer_headers).status_code == 403
    assert (
        client.patch(
            f"{ADMIN}/{rule.id}", json={"rule_code": "X"}, headers=reviewer_headers
        ).status_code
        == 403
    )
    decision = client.post(
        f"{ADMIN}/{rule.id}/decision",
        json={"action": "approve"},
        headers=reviewer_headers,
    )
    assert decision.status_code == 200


def test_admin_eligibility_create_version_and_decide(
    client: TestClient, db_session: Session, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    system = factory.admission_system()
    document = factory.source_document()
    created = client.post(
        ADMIN,
        json={
            "admission_system_id": str(system.id),
            "examination_year": 2025,
            "rule_code": "MIN_AGE",
            "rule_value": {"minimum": 17},
            "source_document_id": str(document.id),
        },
        headers=admin_headers,
    )
    assert created.status_code == 201
    original_id = uuid.UUID(created.json()["id"])
    assert created.json()["verification_status"] == "pending_review"

    versioned = client.patch(
        f"{ADMIN}/{original_id}",
        json={"rule_value": {"minimum": 18}},
        headers=admin_headers,
    )
    assert versioned.status_code == 200
    new_id = uuid.UUID(versioned.json()["id"])
    assert new_id != original_id
    assert versioned.json()["supersedes_id"] == str(original_id)
    assert versioned.json()["verification_status"] == "pending_review"
    assert versioned.json()["rule_value"] == {"minimum": 18}
    assert versioned.json()["rule_code"] == "MIN_AGE"

    db_session.expire_all()
    # The predecessor stays in place until the new version is approved.
    assert (
        db_session.get_one(EligibilityRule, original_id).verification_status
        is VerificationStatus.PENDING_REVIEW
    )

    decided = client.post(
        f"{ADMIN}/{new_id}/decision",
        json={"action": "approve", "reason": "official prospectus"},
        headers=admin_headers,
    )
    assert decided.status_code == 200
    assert decided.json()["verification_status"] == "approved"
    assert decided.json()["verified_by_id"] is not None

    db_session.expire_all()
    assert (
        db_session.get_one(EligibilityRule, original_id).verification_status
        is VerificationStatus.SUPERSEDED
    )
    logs = db_session.execute(select(VerificationLog)).scalars().all()
    approve = next(log for log in logs if log.action is VerificationAction.APPROVE)
    assert approve.new_status is VerificationStatus.APPROVED
    assert approve.reason == "official prospectus"
    assert any(log.action is VerificationAction.SUPERSEDE for log in logs)
    actions = set(db_session.execute(select(AdminAuditLog.action)).scalars().all())
    assert {
        "eligibility_rule.created",
        "eligibility_rule.versioned",
        "eligibility_rule.approved",
    } <= actions

    conflict = client.patch(
        f"{ADMIN}/{original_id}", json={"rule_code": "OLD"}, headers=admin_headers
    )
    assert conflict.status_code == 409


def test_admin_eligibility_validates_references(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    response = client.post(
        ADMIN,
        json={
            "admission_system_id": str(uuid.uuid4()),
            "examination_year": 2025,
            "rule_code": "BAD",
            "source_document_id": str(uuid.uuid4()),
        },
        headers=admin_headers,
    )
    assert response.status_code == 422
    assert response.json()["type"] == "urn:admitiq:problem:invalid-reference"


def test_admin_eligibility_404s(client: TestClient, admin_headers: dict[str, str]) -> None:
    missing = uuid.uuid4()
    assert client.get(f"{ADMIN}/{missing}", headers=admin_headers).status_code == 404
    assert (
        client.patch(
            f"{ADMIN}/{missing}", json={"rule_code": "X"}, headers=admin_headers
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"{ADMIN}/{missing}/decision",
            json={"action": "approve"},
            headers=admin_headers,
        ).status_code
        == 404
    )


def test_admin_eligibility_patch_rejects_null_rule_value(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    rule = factory.eligibility_rule(factory.admission_system())

    response = client.patch(f"{ADMIN}/{rule.id}", json={"rule_value": None}, headers=admin_headers)

    assert response.status_code == 422
    assert response.json()["type"] == "urn:admitiq:problem:validation-error"


def test_admin_eligibility_detail_read(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    rule = factory.eligibility_rule(factory.admission_system())

    response = client.get(f"{ADMIN}/{rule.id}", headers=admin_headers)

    assert response.status_code == 200
    assert response.json()["id"] == str(rule.id)
