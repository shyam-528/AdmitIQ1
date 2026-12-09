"""Counselling-event listing, admin create/version/decision and audit behaviour."""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AdminAuditLog, CounsellingRound, VerificationLog
from app.db.models.enums import VerificationAction, VerificationStatus
from tests.factories import DataFactory

API = "/api/v1/counselling-events"
ADMIN = "/api/v1/admin/counselling-rounds"


def test_public_counselling_list_shows_only_verified_rows(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    system = factory.admission_system()
    auto = factory.counselling_round(system, verification_status=VerificationStatus.AUTO_VERIFIED)
    factory.counselling_round(
        system, round_code="ROUND-2", verification_status=VerificationStatus.PENDING_REVIEW
    )
    factory.counselling_round(
        system, round_code="ROUND-3", verification_status=VerificationStatus.SUPERSEDED
    )

    public = client.get(API)
    assert public.status_code == 200
    assert public.headers["X-Total-Count"] == "1"
    assert [row["id"] for row in public.json()] == [str(auto.id)]

    admin = client.get(ADMIN, headers=admin_headers)
    assert admin.headers["X-Total-Count"] == "3"


def test_public_counselling_filters_and_pagination(
    client: TestClient, factory: DataFactory
) -> None:
    system = factory.admission_system(code="TNEA")
    other_system = factory.admission_system(code="NEET")
    document = factory.source_document()
    target = factory.counselling_round(
        system,
        source_document=document,
        examination_year=2025,
        round_code="R1",
        verification_status=VerificationStatus.APPROVED,
    )
    factory.counselling_round(
        other_system,
        source_document=document,
        examination_year=2024,
        round_code="R2",
        verification_status=VerificationStatus.APPROVED,
    )

    cases = {
        "system": ({"admission_system": "TNEA"}, {target.id}),
        "year": ({"examination_year": 2024}, None),
        "round": ({"round_code": "R2"}, None),
    }
    for label, (params, expected) in cases.items():
        response = client.get(API, params=params)
        assert response.status_code == 200, label
        ids = {uuid.UUID(row["id"]) for row in response.json()}
        if expected is None:
            assert len(ids) == 1, label
        else:
            assert ids == expected, label

    page = client.get(API, params={"limit": 1, "offset": 0})
    assert page.headers["X-Total-Count"] == "2"
    assert len(page.json()) == 1


def test_admin_counselling_permissions(
    client: TestClient,
    factory: DataFactory,
    admin_headers: dict[str, str],
    reviewer_headers: dict[str, str],
    student_headers: dict[str, str],
) -> None:
    system = factory.admission_system()
    round_row = factory.counselling_round(system)
    document = factory.source_document()
    payload = {
        "admission_system_id": str(system.id),
        "examination_year": 2025,
        "round_code": "PERM",
        "source_document_id": str(document.id),
    }

    assert client.get(ADMIN).status_code == 401
    assert client.get(ADMIN, headers=student_headers).status_code == 403
    assert client.get(ADMIN, headers=reviewer_headers).status_code == 200
    assert client.post(ADMIN, json=payload, headers=reviewer_headers).status_code == 403
    assert (
        client.patch(
            f"{ADMIN}/{round_row.id}", json={"round_name": "X"}, headers=reviewer_headers
        ).status_code
        == 403
    )
    decision = client.post(
        f"{ADMIN}/{round_row.id}/decision",
        json={"action": "reject", "reason": "dates changed"},
        headers=reviewer_headers,
    )
    assert decision.status_code == 200
    assert decision.json()["verification_status"] == "rejected"


def test_admin_counselling_create_version_and_decide(
    client: TestClient, db_session: Session, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    system = factory.admission_system()
    document = factory.source_document()
    created = client.post(
        ADMIN,
        json={
            "admission_system_id": str(system.id),
            "examination_year": 2025,
            "round_code": "R1",
            "round_name": "Round 1",
            "starts_at": "2025-06-01T00:00:00Z",
            "ends_at": "2025-06-10T00:00:00Z",
            "source_document_id": str(document.id),
        },
        headers=admin_headers,
    )
    assert created.status_code == 201
    original_id = uuid.UUID(created.json()["id"])

    versioned = client.patch(
        f"{ADMIN}/{original_id}",
        json={"round_name": "Round 1 (revised)"},
        headers=admin_headers,
    )
    assert versioned.status_code == 200
    new_id = uuid.UUID(versioned.json()["id"])
    assert versioned.json()["supersedes_id"] == str(original_id)
    assert versioned.json()["verification_status"] == "pending_review"
    assert versioned.json()["round_name"] == "Round 1 (revised)"
    assert versioned.json()["starts_at"] == created.json()["starts_at"]

    db_session.expire_all()
    # The predecessor stays in place until the new version is approved.
    assert (
        db_session.get_one(CounsellingRound, original_id).verification_status
        is VerificationStatus.PENDING_REVIEW
    )

    decided = client.post(
        f"{ADMIN}/{new_id}/decision",
        json={"action": "approve"},
        headers=admin_headers,
    )
    assert decided.status_code == 200
    assert decided.json()["verification_status"] == "approved"

    db_session.expire_all()
    assert (
        db_session.get_one(CounsellingRound, original_id).verification_status
        is VerificationStatus.SUPERSEDED
    )
    logs = db_session.execute(select(VerificationLog)).scalars().all()
    approve = next(log for log in logs if log.action is VerificationAction.APPROVE)
    assert approve.previous_status is VerificationStatus.PENDING_REVIEW
    assert approve.new_status is VerificationStatus.APPROVED
    assert any(log.action is VerificationAction.SUPERSEDE for log in logs)
    actions = set(db_session.execute(select(AdminAuditLog.action)).scalars().all())
    assert {
        "counselling_round.created",
        "counselling_round.versioned",
        "counselling_round.approved",
    } <= actions


def test_admin_counselling_validates_source_document(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    system = factory.admission_system()
    response = client.post(
        ADMIN,
        json={
            "admission_system_id": str(system.id),
            "examination_year": 2025,
            "round_code": "BAD",
            "source_document_id": str(uuid.uuid4()),
        },
        headers=admin_headers,
    )
    assert response.status_code == 422
    assert response.json()["type"] == "urn:admitiq:problem:invalid-reference"


def test_admin_counselling_404s(client: TestClient, admin_headers: dict[str, str]) -> None:
    missing = uuid.uuid4()
    assert client.get(f"{ADMIN}/{missing}", headers=admin_headers).status_code == 404
    assert (
        client.patch(
            f"{ADMIN}/{missing}", json={"round_name": "X"}, headers=admin_headers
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


def test_admin_counselling_patch_rejects_null_details(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    system = factory.admission_system()
    round_row = factory.counselling_round(system)

    response = client.patch(
        f"{ADMIN}/{round_row.id}", json={"details": None}, headers=admin_headers
    )

    assert response.status_code == 422
    assert response.json()["type"] == "urn:admitiq:problem:validation-error"


def test_admin_counselling_detail_read(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    round_row = factory.counselling_round(factory.admission_system())

    response = client.get(f"{ADMIN}/{round_row.id}", headers=admin_headers)

    assert response.status_code == 200
    assert response.json()["id"] == str(round_row.id)
