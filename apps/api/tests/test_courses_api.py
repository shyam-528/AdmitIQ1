"""Course listing and admin CRUD/deactivate semantics."""

from __future__ import annotations

import uuid
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AdminAuditLog, Course
from tests.factories import DataFactory

API = "/api/v1/courses"
ADMIN = "/api/v1/admin/courses"


def test_list_courses_filters_and_pagination(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    system = factory.admission_system(code="TNEA")
    other_system = factory.admission_system(code="NEET")
    branch = factory.branch(code="CSE")
    college = factory.college()
    other_college = factory.college()
    campus = factory.campus(college)
    target = factory.course(
        college,
        campus=campus,
        admission_system=system,
        branch=branch,
        degree_level="UG",
        name="Test Computer Course",
    )
    other = factory.course(
        other_college,
        admission_system=other_system,
        degree_level="PG",
        name="Test Medical Course",
    )
    inactive = factory.course(college, name="Test Inactive Course", is_active=False)

    assert client.get(API).headers["X-Total-Count"] == "2"

    cases = {
        "college": ({"college_id": str(college.id)}, {target.id}),
        "campus": ({"campus_id": str(campus.id)}, {target.id}),
        "system": ({"admission_system": "NEET"}, {other.id}),
        "branch": ({"branch": "CSE"}, {target.id}),
        "degree": ({"degree_level": "PG"}, {other.id}),
    }
    for label, (params, expected) in cases.items():
        response = client.get(API, params=params)
        assert response.status_code == 200, label
        ids = {uuid.UUID(row["id"]) for row in response.json()}
        assert ids == expected, label

    # Inactive courses are only listed for admins, never on the public API.
    assert inactive.id not in {
        uuid.UUID(row["id"]) for row in client.get(API, params={"include_inactive": True}).json()
    }
    admin_ids = {uuid.UUID(row["id"]) for row in client.get(ADMIN, headers=admin_headers).json()}
    assert {target.id, other.id, inactive.id} <= admin_ids

    page = client.get(API, params={"limit": 1, "offset": 0})
    assert page.headers["X-Total-Count"] == "2"
    assert len(page.json()) == 1


def test_admin_course_permissions(
    client: TestClient,
    factory: DataFactory,
    admin_headers: dict[str, str],
    reviewer_headers: dict[str, str],
    student_headers: dict[str, str],
) -> None:
    college = factory.college()
    payload = {"college_id": str(college.id), "code": "PERM-CRS", "name": "Test Permission Course"}

    assert client.get(ADMIN).status_code == 401
    assert client.get(ADMIN, headers=student_headers).status_code == 403
    assert client.get(ADMIN, headers=reviewer_headers).status_code == 200
    assert client.post(ADMIN, json=payload, headers=reviewer_headers).status_code == 403

    created = client.post(ADMIN, json=payload, headers=admin_headers)
    assert created.status_code == 201
    course_id = created.json()["id"]
    assert (
        client.patch(
            f"{ADMIN}/{course_id}", json={"name": "Test Renamed"}, headers=reviewer_headers
        ).status_code
        == 403
    )
    assert client.delete(f"{ADMIN}/{course_id}", headers=reviewer_headers).status_code == 403


def test_admin_course_create_update_deactivate_audit(
    client: TestClient, db_session: Session, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    college = factory.college()
    campus = factory.campus(college)
    system = factory.admission_system()
    branch = factory.branch()
    document = factory.source_document()

    created = client.post(
        ADMIN,
        json={
            "college_id": str(college.id),
            "campus_id": str(campus.id),
            "branch_id": str(branch.id),
            "admission_system_id": str(system.id),
            "code": "BTECH-CSE",
            "name": "Test B.Tech CSE",
            "degree_level": "UG",
            "duration_years": "4.0",
            "source_document_id": str(document.id),
        },
        headers=admin_headers,
    )
    assert created.status_code == 201
    course_id = uuid.UUID(created.json()["id"])
    assert created.json()["duration_years"] == "4.0"

    updated = client.patch(
        f"{ADMIN}/{course_id}",
        json={"degree_level": "PG", "duration_years": "2.5"},
        headers=admin_headers,
    )
    assert updated.status_code == 200
    assert updated.json()["degree_level"] == "PG"
    assert Decimal(updated.json()["duration_years"]) == Decimal("2.5")

    deleted = client.delete(f"{ADMIN}/{course_id}", headers=admin_headers)
    assert deleted.status_code == 204
    db_session.expire_all()
    assert db_session.get_one(Course, course_id).is_active is False

    actions = (
        db_session.execute(select(AdminAuditLog.action).where(AdminAuditLog.entity_id == course_id))
        .scalars()
        .all()
    )
    assert set(actions) == {"course.created", "course.updated", "course.deactivated"}


def test_admin_course_rejects_campus_from_another_college(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    college = factory.college()
    other_campus = factory.campus(factory.college())

    response = client.post(
        ADMIN,
        json={
            "college_id": str(college.id),
            "campus_id": str(other_campus.id),
            "code": "BAD",
            "name": "Test Bad Course",
        },
        headers=admin_headers,
    )
    assert response.status_code == 422
    assert response.json()["type"] == "urn:admitiq:problem:invalid-reference"


def test_admin_course_duplicate_code_and_unknown_references(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    college = factory.college()
    factory.course(college, code="DUP")

    duplicate = client.post(
        ADMIN,
        json={"college_id": str(college.id), "code": "DUP", "name": "Test Duplicate"},
        headers=admin_headers,
    )
    assert duplicate.status_code == 409

    for field in ("branch_id", "admission_system_id", "source_document_id"):
        response = client.post(
            ADMIN,
            json={
                "college_id": str(college.id),
                "code": f"BAD-{field}",
                "name": "Test Bad Reference",
                field: str(uuid.uuid4()),
            },
            headers=admin_headers,
        )
        assert response.status_code == 422, field
        assert response.json()["type"] == "urn:admitiq:problem:invalid-reference", field


def test_admin_course_404s(client: TestClient, admin_headers: dict[str, str]) -> None:
    missing = uuid.uuid4()
    assert client.get(f"{ADMIN}/{missing}", headers=admin_headers).status_code == 404
    assert (
        client.patch(f"{ADMIN}/{missing}", json={"name": "Test"}, headers=admin_headers).status_code
        == 404
    )
    assert client.delete(f"{ADMIN}/{missing}", headers=admin_headers).status_code == 404


def test_admin_course_patch_rejects_explicit_nulls(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    course = factory.course(factory.college())
    for payload in ({"is_active": None}, {"code": None}, {"name": None}):
        response = client.patch(f"{ADMIN}/{course.id}", json=payload, headers=admin_headers)
        assert response.status_code == 422, payload
        assert response.json()["type"] == "urn:admitiq:problem:validation-error", payload


def test_admin_course_code_cannot_drift(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    college = factory.college()
    course = factory.course(college, code="STABLE-CRS")

    response = client.patch(
        f"{ADMIN}/{course.id}", json={"code": "DRIFTED-CRS"}, headers=admin_headers
    )

    assert response.status_code == 409
    assert response.json()["type"] == "urn:admitiq:problem:conflict"
    assert (
        client.patch(
            f"{ADMIN}/{course.id}", json={"code": "STABLE-CRS"}, headers=admin_headers
        ).status_code
        == 200
    )


def test_admin_course_duration_is_bounded(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    course = factory.course(factory.college())
    for value in ("100", "-1", "2.55"):
        response = client.patch(
            f"{ADMIN}/{course.id}", json={"duration_years": value}, headers=admin_headers
        )
        assert response.status_code == 422, value
    assert (
        client.patch(
            f"{ADMIN}/{course.id}", json={"duration_years": "4.0"}, headers=admin_headers
        ).status_code
        == 200
    )


def test_admin_course_detail_read(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    course = factory.course(factory.college())

    response = client.get(f"{ADMIN}/{course.id}", headers=admin_headers)

    assert response.status_code == 200
    assert response.json()["id"] == str(course.id)
