"""Official college/course importer: creation, de-duplication and source rules.

Every fixture is obviously synthetic ("Test ...", ``*.example.test``); no real
college, branch or course data is used. ``source_url`` is the document the
official codes came from, not a student-facing claim.
"""

from __future__ import annotations

import csv
import hashlib
import io
from dataclasses import dataclass
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import (
    AdminAuditLog,
    BranchTaxonomy,
    College,
    Course,
    SourceDocument,
)
from app.db.models.enums import SourceType
from tests.factories import DataFactory

IMPORT_API = "/api/v1/admin/imports/colleges-courses"
REGISTERED_DOMAIN = "catalog.example.test"
SOURCE_URL = f"https://static.{REGISTERED_DOMAIN}/official/colleges.csv"


@dataclass(frozen=True)
class CatalogContext:
    domain: str


@pytest.fixture
def catalog_context(factory: DataFactory) -> CatalogContext:
    factory.data_source(domain=REGISTERED_DOMAIN)
    return CatalogContext(domain=REGISTERED_DOMAIN)


def _row(context: CatalogContext, **overrides: str) -> dict[str, str]:
    row = {
        "college_code": "TEST-COL-1",
        "college_name": "Test Institute of Technology",
        "course_code": "TEST-CRS-1",
        "course_name": "Test B.E. Computer Science",
        "branch_code": "TEST-BR-1",
        "branch_name": "Test Computer Science and Engineering",
        "source_url": SOURCE_URL,
        "source_type": "official_authority",
    }
    row.update(overrides)
    return row


def _csv_bytes(rows: list[dict[str, str]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(dict.fromkeys(k for row in rows for k in row)))
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


def _post(
    client: TestClient,
    rows: list[dict[str, str]],
    *,
    dry_run: bool = False,
    headers: dict[str, str],
    filename: str = "colleges.csv",
) -> Any:
    response = client.post(
        IMPORT_API,
        files={"file": (filename, _csv_bytes(rows), "text/csv")},
        data={"dry_run": "true"} if dry_run else None,
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()


def _count(db: Session, model: type[Any]) -> int:
    return db.execute(select(func.count()).select_from(model)).scalar_one()


def test_creates_college_branch_and_course_with_provenance(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    catalog_context: CatalogContext,
) -> None:
    rows = [
        _row(catalog_context),
        _row(
            catalog_context,
            course_code="TEST-CRS-2",
            course_name="Test B.E. Electronics",
            branch_code="TEST-BR-2",
            branch_name="Test Electronics and Communication",
        ),
    ]
    body = _post(client, rows, headers=admin_headers)

    assert body["rows_total"] == 2
    assert body["created"] == 2
    assert body["duplicates"] == 0
    assert body["rejected"] == 0
    assert body["colleges_created"] == 1
    assert body["branches_created"] == 2
    assert body["courses_created"] == 2

    document = db_session.execute(select(SourceDocument)).scalar_one()
    assert document.url == SOURCE_URL
    expected_hash = hashlib.sha256(_csv_bytes(rows)).hexdigest()
    assert document.content_hash == expected_hash
    assert document.title == "colleges.csv"
    assert document.status.value == "pending"

    college = db_session.execute(select(College)).scalar_one()
    assert college.code == "TEST-COL-1"
    assert college.name == "Test Institute of Technology"
    assert college.source_document_id == document.id
    assert college.last_verified_at is not None
    assert college.is_synthetic is False

    branches = {
        branch.code: branch for branch in db_session.execute(select(BranchTaxonomy)).scalars()
    }
    assert set(branches) == {"TEST-BR-1", "TEST-BR-2"}
    courses = {course.code: course for course in db_session.execute(select(Course)).scalars()}
    assert set(courses) == {"TEST-CRS-1", "TEST-CRS-2"}
    assert courses["TEST-CRS-1"].college_id == college.id
    assert courses["TEST-CRS-1"].branch_id == branches["TEST-BR-1"].id
    assert courses["TEST-CRS-1"].source_document_id == document.id
    assert courses["TEST-CRS-1"].last_verified_at is not None

    audit = db_session.execute(select(AdminAuditLog)).scalar_one()
    assert audit.action == "college_courses.imported"
    assert audit.entity_type == "college_course_import"
    assert str(audit.entity_id) == body["batch_id"]
    assert audit.after_state is not None
    assert audit.after_state["created"] == 2
    assert audit.after_state["courses_created"] == 2


def test_dry_run_writes_nothing(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    catalog_context: CatalogContext,
) -> None:
    body = _post(
        client,
        [_row(catalog_context)],
        dry_run=True,
        headers=admin_headers,
    )

    assert body["dry_run"] is True
    assert body["created"] == 1
    assert body["colleges_created"] == 1
    assert body["branches_created"] == 1
    assert body["courses_created"] == 1
    for model in (College, BranchTaxonomy, Course, SourceDocument, AdminAuditLog):
        assert _count(db_session, model) == 0, model


def test_rerunning_the_same_file_is_idempotent(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    catalog_context: CatalogContext,
) -> None:
    rows = [_row(catalog_context)]
    first = _post(client, rows, headers=admin_headers)
    assert first["created"] == 1

    second = _post(client, rows, headers=admin_headers)

    assert second["created"] == 0
    assert second["duplicates"] == 1
    assert second["colleges_created"] == 0
    assert second["branches_created"] == 0
    assert second["courses_created"] == 0
    assert _count(db_session, College) == 1
    assert _count(db_session, BranchTaxonomy) == 1
    assert _count(db_session, Course) == 1
    assert _count(db_session, SourceDocument) == 1
    assert _count(db_session, AdminAuditLog) == 2


def test_existing_college_with_another_name_is_not_renamed(
    client: TestClient,
    db_session: Session,
    factory: DataFactory,
    admin_headers: dict[str, str],
    catalog_context: CatalogContext,
) -> None:
    factory.college(code="TEST-COL-1", name="Test Existing Name")

    body = _post(client, [_row(catalog_context)], headers=admin_headers)

    assert body["rejected"] == 1
    assert [error["code"] for error in body["errors"]] == ["college_name_mismatch"]
    college = db_session.execute(select(College)).scalar_one()
    assert college.name == "Test Existing Name"
    assert _count(db_session, Course) == 0


def test_existing_branch_with_another_name_is_not_renamed(
    client: TestClient,
    db_session: Session,
    factory: DataFactory,
    admin_headers: dict[str, str],
    catalog_context: CatalogContext,
) -> None:
    factory.branch(code="TEST-BR-1", name="Test Existing Branch")

    body = _post(client, [_row(catalog_context)], headers=admin_headers)

    assert body["rejected"] == 1
    assert [error["code"] for error in body["errors"]] == ["branch_name_mismatch"]
    assert db_session.execute(select(BranchTaxonomy)).scalar_one().name == "Test Existing Branch"
    assert _count(db_session, Course) == 0


def test_existing_course_with_another_name_or_branch_is_not_changed(
    client: TestClient,
    db_session: Session,
    factory: DataFactory,
    admin_headers: dict[str, str],
    catalog_context: CatalogContext,
) -> None:
    college = factory.college(code="TEST-COL-1", name="Test Institute of Technology")
    stored_branch = factory.branch(code="TEST-BR-STORED", name="Test Stored Branch")
    factory.course(
        college,
        code="TEST-CRS-1",
        name="Test Existing Course",
        branch=stored_branch,
    )

    name_mismatch = _post(client, [_row(catalog_context)], headers=admin_headers)
    assert [error["code"] for error in name_mismatch["errors"]] == ["course_name_mismatch"]

    branch_mismatch = _post(
        client,
        [
            _row(
                catalog_context,
                course_name="Test Existing Course",
                branch_code="TEST-BR-1",
                branch_name="Test New Branch",
            )
        ],
        headers=admin_headers,
    )
    assert [error["code"] for error in branch_mismatch["errors"]] == ["course_branch_mismatch"]
    course = db_session.execute(select(Course)).scalar_one()
    assert course.name == "Test Existing Course"
    assert course.branch_id == stored_branch.id


def test_unregistered_lookalike_and_tier_three_sources_are_rejected(
    client: TestClient,
    db_session: Session,
    factory: DataFactory,
    admin_headers: dict[str, str],
    catalog_context: CatalogContext,
) -> None:
    lookalike = _post(
        client,
        [_row(catalog_context, source_url=f"https://{REGISTERED_DOMAIN}.evil.test/a.csv")],
        headers=admin_headers,
    )
    assert [error["code"] for error in lookalike["errors"]] == ["source_domain_unregistered"]

    source = factory.data_source(domain="tier-three.example.test")
    source.reliability_tier = 3
    db_session.flush()
    tier_three = _post(
        client,
        [
            _row(
                catalog_context,
                source_url="https://tier-three.example.test/a.csv",
            )
        ],
        headers=admin_headers,
    )
    assert [error["code"] for error in tier_three["errors"]] == ["source_tier_unpublishable"]


def test_inactive_and_mistyped_sources_are_rejected(
    client: TestClient,
    db_session: Session,
    factory: DataFactory,
    admin_headers: dict[str, str],
    catalog_context: CatalogContext,
) -> None:
    source = factory.data_source(domain="inactive.example.test")
    source.is_active = False
    db_session.flush()
    inactive = _post(
        client,
        [_row(catalog_context, source_url="https://inactive.example.test/a.csv")],
        headers=admin_headers,
    )
    assert [error["code"] for error in inactive["errors"]] == ["source_inactive"]

    mistyped = _post(
        client,
        [_row(catalog_context, source_type="secondary")],
        headers=admin_headers,
    )
    assert [error["code"] for error in mistyped["errors"]] == ["source_type_mismatch"]


def test_tier_two_institution_source_is_accepted(
    client: TestClient,
    db_session: Session,
    factory: DataFactory,
    admin_headers: dict[str, str],
) -> None:
    domain = "institution.example.test"
    source = factory.data_source(domain=domain, source_type=SourceType.INSTITUTION)
    source.reliability_tier = 2
    db_session.flush()
    row = _row(
        CatalogContext(domain=domain),
        source_url=f"https://{domain}/official/colleges.csv",
        source_type="institution",
    )

    body = _post(client, [row], headers=admin_headers)

    assert body["created"] == 1
    assert body["rejected"] == 0
    assert body["colleges_created"] == 1


def test_rejects_source_url_with_userinfo_or_backslash(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    catalog_context: CatalogContext,
) -> None:
    row = _row(
        catalog_context,
        source_url=f"https://evil.test\\@{REGISTERED_DOMAIN}/official/colleges.csv",
    )

    body = _post(client, [row], dry_run=True, headers=admin_headers)

    assert [error["code"] for error in body["errors"]] == ["source_url_invalid"], body
    assert body["rejected"] == 1
    assert db_session.execute(select(College)).first() is None


def test_dry_run_and_real_run_report_the_same_in_file_conflict(
    client: TestClient,
    admin_headers: dict[str, str],
    catalog_context: CatalogContext,
) -> None:
    rows = [
        _row(catalog_context),
        _row(catalog_context, branch_code="TEST-BR-2", branch_name="Test Other Branch"),
    ]

    dry = _post(client, rows, dry_run=True, headers=admin_headers)
    real = _post(client, rows, headers=admin_headers)

    assert [error["code"] for error in dry["errors"]] == ["conflicting_duplicate"], dry
    assert [error["code"] for error in real["errors"]] == ["conflicting_duplicate"], real
    assert dry["created"] == real["created"] == 1
    assert dry["rejected"] == real["rejected"] == 1


def test_missing_code_stops_only_that_row(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    catalog_context: CatalogContext,
) -> None:
    body = _post(
        client,
        [
            _row(catalog_context, college_code=""),
            _row(catalog_context, course_code="TEST-CRS-2"),
        ],
        headers=admin_headers,
    )

    assert body["rows_total"] == 2
    assert body["created"] == 1
    assert body["rejected"] == 1
    assert [error["row"] for error in body["errors"]] == [2]
    assert [error["code"] for error in body["errors"]] == ["missing_required_value"]
    assert _count(db_session, Course) == 1


def test_conflicting_duplicate_inside_a_dry_run_is_reported(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    catalog_context: CatalogContext,
) -> None:
    body = _post(
        client,
        [
            _row(catalog_context),
            _row(catalog_context, course_name="Test Another Name"),
        ],
        dry_run=True,
        headers=admin_headers,
    )

    assert body["rejected"] == 1
    assert [error["code"] for error in body["errors"]] == ["conflicting_duplicate"]
    assert _count(db_session, Course) == 0


def test_missing_columns_is_a_problem_detail(
    client: TestClient,
    admin_headers: dict[str, str],
) -> None:
    response = client.post(
        IMPORT_API,
        files={
            "file": (
                "colleges.csv",
                b"college_code,college_name\nTEST,Test College\n",
                "text/csv",
            )
        },
        headers=admin_headers,
    )

    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["type"] == "urn:admitiq:problem:missing-columns"
    assert "course_code" in response.json()["detail"]


def test_permissions_are_admin_only(
    client: TestClient,
    factory: DataFactory,
    reviewer_headers: dict[str, str],
    student_headers: dict[str, str],
) -> None:
    factory.data_source(domain=REGISTERED_DOMAIN)
    content = _csv_bytes([_row(CatalogContext(domain=REGISTERED_DOMAIN))])

    anonymous = client.post(IMPORT_API, files={"file": ("colleges.csv", content, "text/csv")})
    student = client.post(
        IMPORT_API,
        files={"file": ("colleges.csv", content, "text/csv")},
        headers=student_headers,
    )
    reviewer = client.post(
        IMPORT_API,
        files={"file": ("colleges.csv", content, "text/csv")},
        headers=reviewer_headers,
    )

    assert anonymous.status_code == 401
    assert student.status_code == 403
    assert reviewer.status_code == 403


def test_unsupported_file_type_is_a_problem_detail(
    client: TestClient,
    admin_headers: dict[str, str],
) -> None:
    response = client.post(
        IMPORT_API,
        files={"file": ("colleges.pdf", b"%PDF-1.7", "application/pdf")},
        headers=admin_headers,
    )

    assert response.status_code == 422
    assert response.json()["type"] == "urn:admitiq:problem:unsupported-file-type"
