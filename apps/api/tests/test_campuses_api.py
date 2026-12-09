"""Campus listing and admin CRUD/delete semantics."""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AdminAuditLog, Campus
from tests.factories import DataFactory

API = "/api/v1/campuses"
ADMIN = "/api/v1/admin/campuses"


def test_list_campuses_filters_and_pagination(client: TestClient, factory: DataFactory) -> None:
    college = factory.college()
    other_college = factory.college()
    chennai = factory.campus(
        college, name="Test Chennai Campus", city="Chennai", state="Tamil Nadu"
    )
    factory.campus(college, name="Test Coimbatore Campus", city="Coimbatore", state="Tamil Nadu")
    factory.campus(other_college, name="Test Mysore Campus", city="Mysore", state="Karnataka")

    all_rows = client.get(API)
    assert all_rows.status_code == 200
    assert all_rows.headers["X-Total-Count"] == "3"

    by_college = client.get(API, params={"college_id": str(college.id)})
    assert by_college.headers["X-Total-Count"] == "2"

    by_state = client.get(API, params={"state": "Karnataka"})
    assert [row["city"] for row in by_state.json()] == ["Mysore"]

    by_city = client.get(API, params={"city": "Chennai"})
    assert [row["id"] for row in by_city.json()] == [str(chennai.id)]

    page = client.get(API, params={"limit": 1, "offset": 1})
    assert page.headers["X-Total-Count"] == "3"
    assert len(page.json()) == 1


def test_admin_campus_permissions(
    client: TestClient,
    factory: DataFactory,
    admin_headers: dict[str, str],
    reviewer_headers: dict[str, str],
    student_headers: dict[str, str],
) -> None:
    college = factory.college()
    payload = {"college_id": str(college.id), "code": "PERM-C", "name": "Test Permission Campus"}

    assert client.get(ADMIN).status_code == 401
    assert client.get(ADMIN, headers=student_headers).status_code == 403
    assert client.get(ADMIN, headers=reviewer_headers).status_code == 200
    assert client.post(ADMIN, json=payload, headers=reviewer_headers).status_code == 403

    created = client.post(ADMIN, json=payload, headers=admin_headers)
    assert created.status_code == 201
    campus_id = created.json()["id"]
    assert (
        client.patch(
            f"{ADMIN}/{campus_id}", json={"city": "Chennai"}, headers=reviewer_headers
        ).status_code
        == 403
    )
    assert client.delete(f"{ADMIN}/{campus_id}", headers=reviewer_headers).status_code == 403


def test_admin_campus_create_update_and_audit(
    client: TestClient, db_session: Session, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    college = factory.college()
    document = factory.source_document()

    created = client.post(
        ADMIN,
        json={
            "college_id": str(college.id),
            "code": "MAIN",
            "name": "Test Main Campus",
            "city": "Chennai",
            "state": "Tamil Nadu",
            "facilities": ["library", "hostel"],
            "source_document_id": str(document.id),
        },
        headers=admin_headers,
    )
    assert created.status_code == 201
    campus_id = uuid.UUID(created.json()["id"])
    assert created.json()["facilities"] == ["library", "hostel"]

    updated = client.patch(
        f"{ADMIN}/{campus_id}",
        json={"city": "Coimbatore", "hostel_available": True},
        headers=admin_headers,
    )
    assert updated.status_code == 200
    assert updated.json()["city"] == "Coimbatore"
    assert updated.json()["hostel_available"] is True
    assert updated.json()["name"] == "Test Main Campus"

    actions = (
        db_session.execute(select(AdminAuditLog.action).where(AdminAuditLog.entity_id == campus_id))
        .scalars()
        .all()
    )
    assert set(actions) == {"campus.created", "campus.updated"}


def test_admin_campus_delete_unreferenced(
    client: TestClient, db_session: Session, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    campus = factory.campus(factory.college())

    response = client.delete(f"{ADMIN}/{campus.id}", headers=admin_headers)

    assert response.status_code == 204
    db_session.expire_all()
    assert db_session.get(Campus, campus.id) is None
    entry = db_session.execute(
        select(AdminAuditLog).where(
            AdminAuditLog.entity_id == campus.id, AdminAuditLog.action == "campus.deleted"
        )
    ).scalar_one()
    assert entry.before_state is not None


def test_admin_campus_delete_conflicts_when_referenced(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    college = factory.college()
    campus = factory.campus(college)
    factory.course(college, campus=campus)

    response = client.delete(f"{ADMIN}/{campus.id}", headers=admin_headers)

    assert response.status_code == 409
    assert response.json()["type"] == "urn:admitiq:problem:conflict"
    assert "courses" in response.json()["detail"]


def test_admin_campus_duplicate_code_and_unknown_college(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    college = factory.college()
    factory.campus(college, code="DUP")

    duplicate = client.post(
        ADMIN,
        json={"college_id": str(college.id), "code": "DUP", "name": "Test Duplicate Campus"},
        headers=admin_headers,
    )
    assert duplicate.status_code == 409

    unknown = client.post(
        ADMIN,
        json={"college_id": str(uuid.uuid4()), "code": "NEW", "name": "Test Campus"},
        headers=admin_headers,
    )
    assert unknown.status_code == 422
    assert unknown.json()["type"] == "urn:admitiq:problem:invalid-reference"


def test_admin_campus_404s(client: TestClient, admin_headers: dict[str, str]) -> None:
    missing = uuid.uuid4()
    assert client.get(f"{ADMIN}/{missing}", headers=admin_headers).status_code == 404
    assert (
        client.patch(f"{ADMIN}/{missing}", json={"city": "X"}, headers=admin_headers).status_code
        == 404
    )
    assert client.delete(f"{ADMIN}/{missing}", headers=admin_headers).status_code == 404


def test_admin_campus_patch_rejects_explicit_nulls(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    campus = factory.campus(factory.college())
    for payload in ({"code": None}, {"name": None}):
        response = client.patch(f"{ADMIN}/{campus.id}", json=payload, headers=admin_headers)
        assert response.status_code == 422, payload
        assert response.json()["type"] == "urn:admitiq:problem:validation-error", payload


def test_admin_campus_coordinates_are_bounded(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    campus = factory.campus(factory.college())
    for payload in (
        {"latitude": "91"},
        {"latitude": "-91"},
        {"longitude": "181"},
        {"longitude": "-181"},
    ):
        response = client.patch(f"{ADMIN}/{campus.id}", json=payload, headers=admin_headers)
        assert response.status_code == 422, payload
    allowed = client.patch(
        f"{ADMIN}/{campus.id}",
        json={"latitude": "13.0827", "longitude": "80.2707"},
        headers=admin_headers,
    )
    assert allowed.status_code == 200


def test_admin_campus_detail_read(
    client: TestClient, factory: DataFactory, admin_headers: dict[str, str]
) -> None:
    campus = factory.campus(factory.college())

    response = client.get(f"{ADMIN}/{campus.id}", headers=admin_headers)

    assert response.status_code == 200
    assert response.json()["id"] == str(campus.id)
