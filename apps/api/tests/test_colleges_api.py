"""College search/detail public endpoints and admin CRUD."""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AdminAuditLog, College
from app.db.models.enums import FeeType, VerificationStatus
from tests.factories import DataFactory

API = "/api/v1/colleges"
ADMIN = "/api/v1/admin/colleges"


def test_list_colleges_returns_active_rows_with_total_count(
    client: TestClient, factory: DataFactory
) -> None:
    factory.college(name="Test Beta Institute", code="BETA")
    factory.college(name="Test Alpha Institute", code="ALPHA")
    factory.college(name="Test Hidden Institute", code="HIDDEN", is_active=False)

    response = client.get(API)

    assert response.status_code == 200
    assert response.headers["X-Total-Count"] == "2"
    assert [row["code"] for row in response.json()] == ["ALPHA", "BETA"]
    assert all("is_active" in row for row in response.json())


def test_list_colleges_always_hides_inactive_from_students(
    client: TestClient, factory: DataFactory
) -> None:
    factory.college(code="ACTIVE")
    factory.college(code="INACTIVE", is_active=False)

    # The public listing has no include_inactive switch; the admin listing does.
    response = client.get(API, params={"include_inactive": True})

    assert response.status_code == 200
    assert response.headers["X-Total-Count"] == "1"
    assert [row["code"] for row in response.json()] == ["ACTIVE"]


def test_list_colleges_pagination(client: TestClient, factory: DataFactory) -> None:
    for index in range(3):
        factory.college(name=f"Test College {index}", code=f"PAGE-{index}")

    response = client.get(API, params={"limit": 1, "offset": 1})

    assert response.status_code == 200
    assert response.headers["X-Total-Count"] == "3"
    assert [row["code"] for row in response.json()] == ["PAGE-1"]


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"limit": 101},
        {"offset": -1},
    ],
)
def test_list_colleges_rejects_invalid_pagination(
    client: TestClient, params: dict[str, int]
) -> None:
    response = client.get(API, params=params)
    assert response.status_code == 422
    assert response.json()["type"] == "urn:admitiq:problem:validation-error"


def test_list_colleges_filters(client: TestClient, factory: DataFactory) -> None:
    system = factory.admission_system(code="TNEA")
    branch = factory.branch(code="CSE")
    target = factory.college(
        code="TARGET",
        name="Test Target College",
        short_name="TTC",
        ownership="government",
    )
    target_campus = factory.campus(target, city="Chennai", state="Tamil Nadu")
    factory.course(target, campus=target_campus, admission_system=system, branch=branch)
    factory.college_alias(target, "Madras Test Institute")
    other = factory.college(code="OTHER", name="Test Other College", ownership="private")
    factory.campus(other, city="Coimbatore", state="Tamil Nadu")

    cases: dict[str, tuple[dict[str, str], set[uuid.UUID]]] = {
        "q-name": ({"q": "target"}, {target.id}),
        "q-short-name": ({"q": "ttc"}, {target.id}),
        "q-code": ({"q": "targ"}, {target.id}),
        "q-alias": ({"q": "madras"}, {target.id}),
        "city": ({"city": "Chennai"}, {target.id}),
        "state": ({"state": "Tamil Nadu"}, {target.id, other.id}),
        "ownership": ({"ownership": "private"}, {other.id}),
        "admission_system": ({"admission_system": "TNEA"}, {target.id}),
        "branch": ({"branch": "CSE"}, {target.id}),
    }
    for label, (params, expected) in cases.items():
        response = client.get(API, params=params)
        assert response.status_code == 200, label
        assert {uuid.UUID(row["id"]) for row in response.json()} == expected, label


def test_list_colleges_q_escapes_like_wildcards(client: TestClient, factory: DataFactory) -> None:
    literal = factory.college(name="Test 100% Engineering College", code="PCT")
    factory.college(name="Test 100X Engineering College", code="X")

    response = client.get(API, params={"q": "100%"})

    assert response.status_code == 200
    assert [row["id"] for row in response.json()] == [str(literal.id)]


def test_college_detail_includes_related_data_and_latest_verified_fees(
    client: TestClient, factory: DataFactory
) -> None:
    college = factory.college()
    campus = factory.campus(college, city="Chennai", state="Tamil Nadu")
    course = factory.course(college, campus=campus)
    factory.placement_statistic(college, year=2025)
    document = factory.source_document()
    factory.fee(
        college,
        source_document=document,
        academic_year=2024,
        amount=Decimal("90000.00"),
        verification_status=VerificationStatus.APPROVED,
    )
    newest = factory.fee(
        college,
        source_document=document,
        academic_year=2025,
        amount=Decimal("120000.00"),
        verification_status=VerificationStatus.AUTO_VERIFIED,
    )
    # Newer but unverified: must never win over a verified row.
    factory.fee(
        college,
        source_document=document,
        academic_year=2026,
        verification_status=VerificationStatus.PENDING_REVIEW,
    )
    hostel = factory.fee(
        college,
        source_document=document,
        academic_year=2026,
        fee_type=FeeType.HOSTEL,
        verification_status=VerificationStatus.APPROVED,
    )

    response = client.get(f"{API}/{college.id}")

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == college.code
    assert [row["id"] for row in body["campuses"]] == [str(campus.id)]
    assert [row["id"] for row in body["courses"]] == [str(course.id)]
    assert len(body["placement_statistics"]) == 1
    latest = {row["fee_type"]: row for row in body["latest_fees"]}
    assert latest["tuition"]["id"] == str(newest.id)
    assert latest["tuition"]["amount"] == "120000.00"
    assert latest["hostel"]["id"] == str(hostel.id)


def test_college_detail_hides_inactive_courses_by_default(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    college = factory.college()
    active = factory.course(college)
    inactive = factory.course(college, is_active=False)

    body = client.get(f"{API}/{college.id}").json()
    assert [row["id"] for row in body["courses"]] == [str(active.id)]
    assert body["courses"][0]["is_active"] is True

    # The public detail has no include_inactive switch; only the admin view does.
    ignored = client.get(f"{API}/{college.id}", params={"include_inactive": True}).json()
    assert [row["id"] for row in ignored["courses"]] == [str(active.id)]

    admin = client.get(f"{ADMIN}/{college.id}", headers=admin_headers).json()
    assert {row["id"] for row in admin["courses"]} == {str(active.id), str(inactive.id)}


def test_college_detail_returns_empty_lists_when_absent(
    client: TestClient, factory: DataFactory
) -> None:
    college = factory.college()

    body = client.get(f"{API}/{college.id}").json()

    assert body["campuses"] == []
    assert body["courses"] == []
    assert body["placement_statistics"] == []
    assert body["latest_fees"] == []


def test_college_detail_404(client: TestClient) -> None:
    response = client.get(f"{API}/{uuid.uuid4()}")
    assert response.status_code == 404
    assert response.json()["type"] == "urn:admitiq:problem:not-found"


def test_admin_college_permissions(
    client: TestClient,
    admin_headers: dict[str, str],
    reviewer_headers: dict[str, str],
    student_headers: dict[str, str],
) -> None:
    assert client.get(ADMIN).status_code == 401
    assert client.get(ADMIN, headers=student_headers).status_code == 403
    assert client.get(ADMIN, headers=reviewer_headers).status_code == 200

    payload = {"code": "PERM-1", "name": "Test Permission College"}
    assert client.post(ADMIN, json=payload, headers=reviewer_headers).status_code == 403
    assert client.post(ADMIN, json=payload, headers=student_headers).status_code == 403

    created = client.post(ADMIN, json=payload, headers=admin_headers)
    assert created.status_code == 201
    college_id = created.json()["id"]
    assert (
        client.patch(
            f"{ADMIN}/{college_id}", json={"name": "Test Renamed"}, headers=reviewer_headers
        ).status_code
        == 403
    )
    assert client.delete(f"{ADMIN}/{college_id}", headers=reviewer_headers).status_code == 403
    assert client.get(f"{ADMIN}/{college_id}", headers=reviewer_headers).status_code == 200


def test_admin_college_crud_writes_audit_log(
    client: TestClient, db_session: Session, admin_headers: dict[str, str]
) -> None:
    created = client.post(
        ADMIN,
        json={"code": "ADM-1", "name": "Test Admin College"},
        headers=admin_headers,
    )
    assert created.status_code == 201
    college_id = uuid.UUID(created.json()["id"])

    updated = client.patch(
        f"{ADMIN}/{college_id}",
        json={"name": "Test Admin College Renamed", "is_active": False},
        headers=admin_headers,
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Test Admin College Renamed"
    assert updated.json()["is_active"] is False

    deleted = client.delete(f"{ADMIN}/{college_id}", headers=admin_headers)
    assert deleted.status_code == 204
    db_session.expire_all()
    assert db_session.get_one(College, college_id).is_active is False

    entries = (
        db_session.execute(select(AdminAuditLog).where(AdminAuditLog.entity_id == college_id))
        .scalars()
        .all()
    )
    assert {entry.action for entry in entries} == {
        "college.created",
        "college.updated",
        "college.deactivated",
    }
    assert all(entry.actor_id is not None for entry in entries)
    assert all(entry.request_id for entry in entries)
    updated_entry = next(entry for entry in entries if entry.action == "college.updated")
    assert updated_entry.before_state is not None
    assert updated_entry.after_state is not None
    assert updated_entry.before_state["name"] != updated_entry.after_state["name"]


def test_admin_list_includes_inactive_colleges(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    factory.college(code="ADMIN-ACTIVE")
    factory.college(code="ADMIN-INACTIVE", is_active=False)

    response = client.get(ADMIN, headers=admin_headers)

    assert response.status_code == 200
    assert response.headers["X-Total-Count"] == "2"
    assert {row["code"] for row in response.json()} == {"ADMIN-ACTIVE", "ADMIN-INACTIVE"}


def test_admin_create_college_duplicate_code(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    factory.college(code="DUP")
    response = client.post(
        ADMIN, json={"code": "DUP", "name": "Test Duplicate"}, headers=admin_headers
    )
    assert response.status_code == 409
    assert response.json()["type"] == "urn:admitiq:problem:conflict"


def test_admin_create_college_unknown_source_document(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    response = client.post(
        ADMIN,
        json={
            "code": "SRC-1",
            "name": "Test Source College",
            "source_document_id": str(uuid.uuid4()),
        },
        headers=admin_headers,
    )
    assert response.status_code == 422
    assert response.json()["type"] == "urn:admitiq:problem:invalid-reference"


def test_admin_college_404s(client: TestClient, admin_headers: dict[str, str]) -> None:
    missing = uuid.uuid4()
    assert client.get(f"{ADMIN}/{missing}", headers=admin_headers).status_code == 404
    assert (
        client.patch(f"{ADMIN}/{missing}", json={"name": "Test"}, headers=admin_headers).status_code
        == 404
    )
    assert client.delete(f"{ADMIN}/{missing}", headers=admin_headers).status_code == 404


def test_admin_college_patch_rejects_explicit_nulls(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    college = factory.college()
    for payload in ({"is_active": None}, {"code": None}, {"name": None}):
        response = client.patch(f"{ADMIN}/{college.id}", json=payload, headers=admin_headers)
        assert response.status_code == 422, payload
        assert response.json()["type"] == "urn:admitiq:problem:validation-error", payload


def test_admin_college_code_cannot_drift(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    college = factory.college(code="STABLE-CODE")

    response = client.patch(
        f"{ADMIN}/{college.id}", json={"code": "DRIFTED-CODE"}, headers=admin_headers
    )

    assert response.status_code == 409
    assert response.json()["type"] == "urn:admitiq:problem:conflict"
    # Sending the same code is a no-op, not an error.
    assert (
        client.patch(
            f"{ADMIN}/{college.id}", json={"code": "STABLE-CODE"}, headers=admin_headers
        ).status_code
        == 200
    )


def test_college_detail_latest_fees_are_grouped_by_course_and_campus(
    client: TestClient, factory: DataFactory
) -> None:
    college = factory.college()
    campus = factory.campus(college)
    course = factory.course(college)
    document = factory.source_document()
    factory.fee(
        college,
        source_document=document,
        academic_year=2025,
        verification_status=VerificationStatus.APPROVED,
    )
    factory.fee(
        college,
        source_document=document,
        course=course,
        academic_year=2024,
        verification_status=VerificationStatus.APPROVED,
    )
    factory.fee(
        college,
        source_document=document,
        campus=campus,
        academic_year=2024,
        verification_status=VerificationStatus.APPROVED,
    )

    body = client.get(f"{API}/{college.id}").json()

    keys = {(row["fee_type"], row["course_id"], row["campus_id"]) for row in body["latest_fees"]}
    assert keys == {
        ("tuition", None, None),
        ("tuition", str(course.id), None),
        ("tuition", None, str(campus.id)),
    }
