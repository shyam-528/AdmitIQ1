"""Fee listing, admin create/version/decision and audit behaviour."""

from __future__ import annotations

import uuid
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AdminAuditLog, FeeStructure, VerificationLog
from app.db.models.enums import (
    FeeType,
    VerificationAction,
    VerificationStatus,
)
from tests.factories import DataFactory

API = "/api/v1/fees"
ADMIN = "/api/v1/admin/fees"


def _payload(factory: DataFactory, **overrides: object) -> dict[str, object]:
    college = factory.college()
    document = factory.source_document()
    payload: dict[str, object] = {
        "college_id": str(college.id),
        "academic_year": 2025,
        "fee_type": "tuition",
        "amount": "150000.50",
        "source_document_id": str(document.id),
    }
    payload.update(overrides)
    return payload


def test_public_fee_list_shows_only_verified_rows(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    college = factory.college()
    document = factory.source_document()
    auto = factory.fee(
        college, source_document=document, verification_status=VerificationStatus.AUTO_VERIFIED
    )
    approved = factory.fee(
        college,
        source_document=document,
        fee_type=FeeType.HOSTEL,
        verification_status=VerificationStatus.APPROVED,
    )
    factory.fee(
        college, source_document=document, verification_status=VerificationStatus.PENDING_REVIEW
    )
    factory.fee(college, source_document=document, verification_status=VerificationStatus.REJECTED)
    factory.fee(
        college, source_document=document, verification_status=VerificationStatus.SUPERSEDED
    )

    public = client.get(API)
    assert public.status_code == 200
    assert public.headers["X-Total-Count"] == "2"
    assert {uuid.UUID(row["id"]) for row in public.json()} == {auto.id, approved.id}

    admin = client.get(ADMIN, headers=admin_headers)
    assert admin.status_code == 200
    assert admin.headers["X-Total-Count"] == "5"

    pending = client.get(
        ADMIN, params={"verification_status": "pending_review"}, headers=admin_headers
    )
    assert pending.headers["X-Total-Count"] == "1"


def test_public_fee_filters_and_pagination(client: TestClient, factory: DataFactory) -> None:
    college = factory.college()
    other_college = factory.college()
    course = factory.course(college)
    document = factory.source_document()
    tuition_2025 = factory.fee(
        college,
        source_document=document,
        course=course,
        academic_year=2025,
        fee_type=FeeType.TUITION,
        verification_status=VerificationStatus.APPROVED,
    )
    hostel_2024 = factory.fee(
        college,
        source_document=document,
        academic_year=2024,
        fee_type=FeeType.HOSTEL,
        verification_status=VerificationStatus.APPROVED,
    )
    factory.fee(
        other_college,
        source_document=document,
        verification_status=VerificationStatus.APPROVED,
    )

    cases = {
        "college": ({"college_id": str(college.id)}, {tuition_2025.id, hostel_2024.id}),
        "course": ({"course_id": str(course.id)}, {tuition_2025.id}),
        "year": ({"academic_year": 2024}, {hostel_2024.id}),
        "type": ({"fee_type": "hostel"}, {hostel_2024.id}),
    }
    for label, (params, expected) in cases.items():
        response = client.get(API, params=params)
        assert response.status_code == 200, label
        assert {uuid.UUID(row["id"]) for row in response.json()} == expected, label

    page = client.get(API, params={"limit": 2, "offset": 0})
    assert page.headers["X-Total-Count"] == "3"
    assert len(page.json()) == 2
    # Deterministic order: newest academic year first, then a stable slice.
    full = client.get(API, params={"limit": 100}).json()
    assert [row["id"] for row in page.json()] == [row["id"] for row in full[:2]]
    assert all(row["academic_year"] == 2025 for row in page.json())


def test_admin_fee_permissions(
    client: TestClient,
    factory: DataFactory,
    admin_headers: dict[str, str],
    reviewer_headers: dict[str, str],
    student_headers: dict[str, str],
) -> None:
    fee = factory.fee(factory.college())

    assert client.get(ADMIN).status_code == 401
    assert client.get(ADMIN, headers=student_headers).status_code == 403
    assert client.get(ADMIN, headers=reviewer_headers).status_code == 200

    payload = _payload(factory)
    assert client.post(ADMIN, json=payload, headers=reviewer_headers).status_code == 403
    assert client.post(ADMIN, json=payload, headers=student_headers).status_code == 403
    assert (
        client.patch(
            f"{ADMIN}/{fee.id}", json={"amount": "1.00"}, headers=reviewer_headers
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"{ADMIN}/{fee.id}/decision",
            json={"action": "approve"},
            headers=student_headers,
        ).status_code
        == 403
    )
    allowed = client.post(
        f"{ADMIN}/{fee.id}/decision",
        json={"action": "approve", "reason": "reviewer checked the source"},
        headers=reviewer_headers,
    )
    assert allowed.status_code == 200
    assert allowed.json()["verification_status"] == "approved"


def test_admin_create_fee_validates_references(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    missing_source = client.post(
        ADMIN,
        json={
            "college_id": str(factory.college().id),
            "academic_year": 2025,
            "fee_type": "tuition",
            "amount": "100.00",
        },
        headers=admin_headers,
    )
    assert missing_source.status_code == 422

    unknown_source = client.post(
        ADMIN,
        json=_payload(factory, source_document_id=str(uuid.uuid4())),
        headers=admin_headers,
    )
    assert unknown_source.status_code == 422
    assert unknown_source.json()["type"] == "urn:admitiq:problem:invalid-reference"

    unknown_college = client.post(
        ADMIN,
        json=_payload(factory, college_id=str(uuid.uuid4())),
        headers=admin_headers,
    )
    assert unknown_college.status_code == 422

    college = factory.college()
    other_campus = factory.campus(factory.college())
    wrong_campus = client.post(
        ADMIN,
        json=_payload(factory, college_id=str(college.id), campus_id=str(other_campus.id)),
        headers=admin_headers,
    )
    assert wrong_campus.status_code == 422


def test_admin_create_fee_is_pending_and_audited(
    client: TestClient, db_session: Session, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    response = client.post(ADMIN, json=_payload(factory), headers=admin_headers)

    assert response.status_code == 201
    body = response.json()
    assert body["verification_status"] == "pending_review"
    assert body["verified_by_id"] is None
    assert body["verified_at"] is None
    assert body["amount"] == "150000.50"
    assert body["supersedes_id"] is None

    entry = db_session.execute(
        select(AdminAuditLog).where(
            AdminAuditLog.entity_id == uuid.UUID(body["id"]),
            AdminAuditLog.action == "fee.created",
        )
    ).scalar_one()
    assert entry.request_id
    assert entry.after_state is not None
    assert entry.after_state["verification_status"] == "pending_review"


def test_admin_patch_fee_creates_new_version(
    client: TestClient, db_session: Session, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    created = client.post(ADMIN, json=_payload(factory), headers=admin_headers)
    original_id = uuid.UUID(created.json()["id"])

    response = client.patch(
        f"{ADMIN}/{original_id}",
        json={"amount": "175000.00", "fee_type": "hostel"},
        headers=admin_headers,
    )

    assert response.status_code == 200
    new_body = response.json()
    new_id = uuid.UUID(new_body["id"])
    assert new_id != original_id
    assert new_body["supersedes_id"] == str(original_id)
    assert new_body["verification_status"] == "pending_review"
    assert new_body["amount"] == "175000.00"
    assert new_body["fee_type"] == "hostel"
    # Unsupplied fields are copied from the previous version.
    assert new_body["academic_year"] == created.json()["academic_year"]
    assert new_body["source_document_id"] == created.json()["source_document_id"]

    db_session.expire_all()
    old = db_session.get_one(FeeStructure, original_id)
    new = db_session.get_one(FeeStructure, new_id)
    # Creating a version leaves the predecessor visible until the version is approved.
    assert old.verification_status is VerificationStatus.PENDING_REVIEW
    assert new.verification_status is VerificationStatus.PENDING_REVIEW
    assert new.content_hash != old.content_hash

    entries = (
        db_session.execute(select(AdminAuditLog.action).where(AdminAuditLog.entity_id == new_id))
        .scalars()
        .all()
    )
    assert entries == ["fee.versioned"]

    # A row with a pending successor can never be edited again (no forked versions).
    again = client.patch(f"{ADMIN}/{original_id}", json={"amount": "1.00"}, headers=admin_headers)
    assert again.status_code == 409

    # Approving the successor supersedes the predecessor and records the action.
    approved = client.post(
        f"{ADMIN}/{new_id}/decision", json={"action": "approve"}, headers=admin_headers
    )
    assert approved.status_code == 200
    db_session.expire_all()
    assert db_session.get_one(FeeStructure, original_id).verification_status is (
        VerificationStatus.SUPERSEDED
    )
    logs = db_session.execute(select(VerificationLog)).scalars().all()
    assert {log.action for log in logs} == {
        VerificationAction.APPROVE,
        VerificationAction.SUPERSEDE,
    }
    supersede = next(log for log in logs if log.action is VerificationAction.SUPERSEDE)
    assert supersede.previous_status is VerificationStatus.PENDING_REVIEW
    assert supersede.new_status is VerificationStatus.SUPERSEDED
    assert supersede.details["superseded_by"] == str(new_id)


def test_rejecting_a_new_version_keeps_the_predecessor_status(
    client: TestClient, db_session: Session, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    fee = factory.fee(factory.college(), verification_status=VerificationStatus.APPROVED)
    versioned = client.patch(f"{ADMIN}/{fee.id}", json={"amount": "2.00"}, headers=admin_headers)
    assert versioned.status_code == 200
    new_id = uuid.UUID(versioned.json()["id"])

    rejected = client.post(
        f"{ADMIN}/{new_id}/decision", json={"action": "reject"}, headers=admin_headers
    )
    assert rejected.status_code == 200

    db_session.expire_all()
    assert db_session.get_one(FeeStructure, fee.id).verification_status is (
        VerificationStatus.APPROVED
    )
    actions = set(db_session.execute(select(VerificationLog.action)).scalars().all())
    assert actions == {VerificationAction.REJECT}


def test_approving_a_later_version_supersedes_every_ancestor(
    client: TestClient, db_session: Session, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    """A approved -> B (supersedes A) rejected -> C (supersedes B) approved.

    C is inserted directly because versioning a rejected row is refused (see
    the next test); this is the legacy chain state an approval must still clean
    up so A does not stay publicly visible next to C.
    """
    college = factory.college()
    a = factory.fee(college, verification_status=VerificationStatus.APPROVED)
    versioned = client.patch(f"{ADMIN}/{a.id}", json={"amount": "2.00"}, headers=admin_headers)
    assert versioned.status_code == 200
    b_id = uuid.UUID(versioned.json()["id"])
    rejected = client.post(
        f"{ADMIN}/{b_id}/decision", json={"action": "reject"}, headers=admin_headers
    )
    assert rejected.status_code == 200

    b = db_session.get_one(FeeStructure, b_id)
    c = factory.fee(
        college,
        supersedes_id=b.id,
        verification_status=VerificationStatus.PENDING_REVIEW,
    )

    approved = client.post(
        f"{ADMIN}/{c.id}/decision", json={"action": "approve"}, headers=admin_headers
    )
    assert approved.status_code == 200

    db_session.expire_all()
    assert (
        db_session.get_one(FeeStructure, a.id).verification_status is VerificationStatus.SUPERSEDED
    )
    assert (
        db_session.get_one(FeeStructure, b_id).verification_status is VerificationStatus.SUPERSEDED
    )
    assert db_session.get_one(FeeStructure, c.id).verification_status is VerificationStatus.APPROVED
    supersede_logs = (
        db_session.execute(
            select(VerificationLog).where(VerificationLog.action == VerificationAction.SUPERSEDE)
        )
        .scalars()
        .all()
    )
    assert {log.details["entity_id"] for log in supersede_logs} == {str(a.id), str(b_id)}
    assert all(log.details["superseded_by"] == str(c.id) for log in supersede_logs)
    assert {log.previous_status for log in supersede_logs} == {
        VerificationStatus.APPROVED,
        VerificationStatus.REJECTED,
    }
    public = client.get(API)
    assert {uuid.UUID(row["id"]) for row in public.json()} == {c.id}


def test_rejected_row_cannot_be_versioned(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    fee = factory.fee(factory.college(), verification_status=VerificationStatus.REJECTED)

    response = client.patch(f"{ADMIN}/{fee.id}", json={"amount": "2.00"}, headers=admin_headers)

    assert response.status_code == 409
    assert response.json()["type"] == "urn:admitiq:problem:conflict"
    assert "create a new row" in response.json()["detail"]


def test_admin_fee_decision_writes_verification_log(
    client: TestClient, db_session: Session, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    fee = factory.fee(factory.college())

    approved = client.post(
        f"{ADMIN}/{fee.id}/decision",
        json={"action": "approve", "reason": "matches the official notification"},
        headers=admin_headers,
    )
    assert approved.status_code == 200
    assert approved.json()["verification_status"] == "approved"
    assert approved.json()["verified_by_id"] is not None
    assert approved.json()["verified_at"] is not None

    rejected_fee = factory.fee(factory.college())
    rejected = client.post(
        f"{ADMIN}/{rejected_fee.id}/decision",
        json={"action": "reject"},
        headers=admin_headers,
    )
    assert rejected.status_code == 200
    assert rejected.json()["verification_status"] == "rejected"

    logs = (
        db_session.execute(select(VerificationLog).order_by(VerificationLog.created_at))
        .scalars()
        .all()
    )
    assert [log.action for log in logs] == [
        VerificationAction.APPROVE,
        VerificationAction.REJECT,
    ]
    assert logs[0].previous_status is VerificationStatus.PENDING_REVIEW
    assert logs[0].new_status is VerificationStatus.APPROVED
    assert logs[0].reason == "matches the official notification"
    assert logs[0].actor_id is not None
    assert logs[0].details["entity_id"] == str(fee.id)

    audit_actions = set(db_session.execute(select(AdminAuditLog.action)).scalars().all())
    assert {"fee.approved", "fee.rejected"} <= audit_actions


def test_admin_fee_decision_on_superseded_row_conflicts(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    fee = factory.fee(factory.college())
    versioned = client.patch(f"{ADMIN}/{fee.id}", json={"amount": "2.00"}, headers=admin_headers)
    assert versioned.status_code == 200
    new_id = versioned.json()["id"]

    # The predecessor is only superseded once its successor is approved.
    approved = client.post(
        f"{ADMIN}/{new_id}/decision", json={"action": "approve"}, headers=admin_headers
    )
    assert approved.status_code == 200

    response = client.post(
        f"{ADMIN}/{fee.id}/decision",
        json={"action": "approve"},
        headers=admin_headers,
    )
    assert response.status_code == 409


def test_admin_fee_404s(client: TestClient, admin_headers: dict[str, str]) -> None:
    missing = uuid.uuid4()
    assert client.get(f"{ADMIN}/{missing}", headers=admin_headers).status_code == 404
    assert (
        client.patch(
            f"{ADMIN}/{missing}", json={"amount": "1.00"}, headers=admin_headers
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


def test_fee_decimal_is_a_string_in_json(client: TestClient, factory: DataFactory) -> None:
    fee = factory.fee(
        factory.college(),
        amount=Decimal("123456.78"),
        verification_status=VerificationStatus.APPROVED,
    )
    body = client.get(API).json()
    assert body[0]["id"] == str(fee.id)
    assert body[0]["amount"] == "123456.78"


def test_admin_fee_amount_is_bounded(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    fee = factory.fee(factory.college())
    for amount in ("10000000000", "-1", "1.005"):
        response = client.patch(f"{ADMIN}/{fee.id}", json={"amount": amount}, headers=admin_headers)
        assert response.status_code == 422, amount
    assert (
        client.patch(
            f"{ADMIN}/{fee.id}", json={"amount": "9999999999.99"}, headers=admin_headers
        ).status_code
        == 200
    )


def test_admin_fee_detail_read(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    fee = factory.fee(factory.college())

    response = client.get(f"{ADMIN}/{fee.id}", headers=admin_headers)

    assert response.status_code == 200
    assert response.json()["id"] == str(fee.id)
