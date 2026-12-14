"""Admin review of imported admission records: list, read, decide and bulk approve.

Every fixture is obviously synthetic ("Test ...", ``*.example.test``); no real
admission data is used. Rows are created through the real importer endpoint so
the import logs, source documents and conflicts are genuine.
"""

from __future__ import annotations

import csv
import io
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, get_args

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.problems import ProblemError
from app.db.models import (
    AdminAuditLog,
    AdmissionRecord,
    DataConflict,
    DataSource,
    User,
    VerificationLog,
)
from app.db.models.enums import (
    ConflictStatus,
    VerificationAction,
    VerificationStatus,
)
from app.schemas.admission_records import SkipCode
from app.services import admission_records as review_service
from tests.factories import DataFactory

IMPORT_API = "/api/v1/admin/imports/admission-records"
API = "/api/v1/admin/admission-records"
DOMAIN = "records.example.test"
VERIFIED_STATUSES = (VerificationStatus.AUTO_VERIFIED, VerificationStatus.APPROVED)


@dataclass(frozen=True)
class ImportContext:
    system_code: str
    examination_code: str
    college_code: str
    course_code: str
    domain: str


@pytest.fixture
def import_context(factory: DataFactory) -> ImportContext:
    """Synthetic reference rows the importer needs."""
    system = factory.admission_system(code="TEST-SYS")
    factory.examination(system, code="TEST-EXAM")
    college = factory.college(code="TEST-COL")
    factory.course(college, code="TEST-CRS")
    factory.data_source(domain=DOMAIN)
    return ImportContext(
        system_code="TEST-SYS",
        examination_code="TEST-EXAM",
        college_code="TEST-COL",
        course_code="TEST-CRS",
        domain=DOMAIN,
    )


def _row(context: ImportContext, **overrides: str) -> dict[str, str]:
    row = {
        "source_url": f"https://{context.domain}/official/cutoffs.csv",
        "source_type": "official_authority",
        "year": "2025",
        "admission_system": context.system_code,
        "examination": context.examination_code,
        "college": context.college_code,
        "course": context.course_code,
        "round_code": "R1",
        "quota_code": "GQ",
        "category_code": "GEN",
        "metric_type": "TNEA_CUTOFF_MARK",
        "closing_value": "150.5",
    }
    row.update(overrides)
    return row


def _import(
    client: TestClient,
    headers: dict[str, str],
    rows: list[dict[str, str]],
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(dict.fromkeys(k for row in rows for k in row)))
    writer.writeheader()
    writer.writerows(rows)
    response = client.post(
        IMPORT_API,
        files={"file": ("cutoffs.csv", buffer.getvalue().encode("utf-8"), "text/csv")},
        data={"dry_run": "true"} if dry_run else None,
        headers=headers,
    )
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def _records(db: Session) -> list[AdmissionRecord]:
    return list(
        db.execute(
            select(AdmissionRecord).order_by(
                AdmissionRecord.examination_year, AdmissionRecord.created_at
            )
        )
        .scalars()
        .all()
    )


def _record_by_closing(db: Session, value: str, *, round_code: str) -> AdmissionRecord:
    return db.execute(
        select(AdmissionRecord).where(
            AdmissionRecord.closing_value == Decimal(value),
            AdmissionRecord.round_code == round_code,
        )
    ).scalar_one()


def _status(db: Session, record_id: uuid.UUID) -> VerificationStatus:
    record = db.get(AdmissionRecord, record_id)
    assert record is not None
    return record.verification_status


def _count(db: Session, model: type[Any], *criteria: Any) -> int:
    statement = select(func.count()).select_from(model)
    for criterion in criteria:
        statement = statement.where(criterion)
    return db.execute(statement).scalar_one()


def _statuses(db: Session) -> dict[uuid.UUID, VerificationStatus]:
    return {record.id: record.verification_status for record in _records(db)}


def _admin_id(db: Session) -> uuid.UUID:
    return db.execute(select(User.id).where(User.email == "admin@example.test")).scalar_one()


def test_imported_records_stay_pending_and_out_of_the_student_query(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    report = _import(client, admin_headers, [_row(import_context)])
    assert report["imported"] == 1

    record = _records(db_session)[0]
    assert record.verification_status is VerificationStatus.PENDING_REVIEW
    assert record.verified_by_id is None
    assert record.verified_at is None

    # Public reads (for example the prediction service) filter on exactly these
    # statuses, so a pending import can never reach a student.
    visible = (
        db_session.execute(
            select(AdmissionRecord.id).where(
                AdmissionRecord.verification_status.in_(VERIFIED_STATUSES)
            )
        )
        .scalars()
        .all()
    )
    assert visible == []
    assert _count(db_session, VerificationLog) == 1
    assert (
        db_session.execute(select(VerificationLog.action)).scalar_one() is VerificationAction.IMPORT
    )
    assert (
        db_session.execute(select(AdminAuditLog.action)).scalar_one()
        == "admission_records.imported"
    )


def test_admin_and_reviewer_can_list_and_read_a_record(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    reviewer_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    _import(client, admin_headers, [_row(import_context, opening_value="160")])

    listing = client.get(API, headers=admin_headers)
    assert listing.status_code == 200, listing.text
    assert listing.headers["X-Total-Count"] == "1"
    item = listing.json()[0]
    assert item["admission_system_code"] == import_context.system_code
    assert item["examination_code"] == import_context.examination_code
    assert item["examination_year"] == 2025
    assert item["college_code"] == import_context.college_code
    assert item["course_code"] == import_context.course_code
    assert item["round_code"] == "R1"
    assert item["quota_code"] == "GQ"
    assert item["category_code"] == "GEN"
    assert item["metric_type"] == "TNEA_CUTOFF_MARK"
    assert item["opening_value"] == "160.0000"
    assert item["closing_value"] == "150.5000"
    assert item["verification_status"] == "pending_review"
    assert item["source_url"] == _row(import_context)["source_url"]

    detail = client.get(f"{API}/{item['id']}", headers=reviewer_headers)
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["raw_row"]["closing_value"] == "150.5"
    assert body["source_document"]["url"] == body["source_url"]
    assert len(body["verification_logs"]) == 1
    assert body["verification_logs"][0]["action"] == "import"
    assert body["conflicts"] == []


def test_approve_writes_status_verifier_log_and_audit(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    _import(client, admin_headers, [_row(import_context)])
    record = _records(db_session)[0]
    admin_id = _admin_id(db_session)

    response = client.post(
        f"{API}/{record.id}/decision",
        json={"action": "approve", "reason": "Checked against the official PDF."},
        headers=admin_headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["verification_status"] == "approved"
    assert body["verified_by_id"] == str(admin_id)
    assert body["verified_at"] is not None

    db_session.expire_all()
    stored = db_session.get(AdmissionRecord, record.id)
    assert stored is not None
    assert stored.verification_status is VerificationStatus.APPROVED
    assert stored.verified_by_id == admin_id
    assert stored.verified_at is not None

    log = db_session.execute(
        select(VerificationLog).where(VerificationLog.action == VerificationAction.APPROVE)
    ).scalar_one()
    assert log.admission_record_id == record.id
    assert log.source_document_id == stored.source_document_id
    assert log.previous_status is VerificationStatus.PENDING_REVIEW
    assert log.new_status is VerificationStatus.APPROVED
    assert log.reason == "Checked against the official PDF."
    assert log.details == {"entity_type": "admission_record", "entity_id": str(record.id)}

    audit = db_session.execute(
        select(AdminAuditLog).where(AdminAuditLog.action == "admission_record.approved")
    ).scalar_one()
    assert audit.entity_type == "admission_record"
    assert audit.entity_id == record.id
    assert audit.actor_id == admin_id
    assert audit.before_state == {"verification_status": "pending_review"}
    assert audit.after_state is not None
    assert audit.after_state["verification_status"] == "approved"
    assert audit.after_state["reason"] == "Checked against the official PDF."


def test_reviewer_can_approve_and_bulk_approve(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    reviewer_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    report = _import(
        client,
        admin_headers,
        [_row(import_context, round_code="R1"), _row(import_context, round_code="R2")],
    )
    first = db_session.execute(
        select(AdmissionRecord).where(AdmissionRecord.round_code == "R1")
    ).scalar_one()

    decision = client.post(
        f"{API}/{first.id}/decision",
        json={"action": "approve"},
        headers=reviewer_headers,
    )
    assert decision.status_code == 200, decision.text
    assert decision.json()["verification_status"] == "approved"

    bulk = client.post(
        f"{API}/bulk-approve",
        json={"batch_id": report["batch_id"], "dry_run": False},
        headers=reviewer_headers,
    )
    assert bulk.status_code == 200, bulk.text
    body = bulk.json()
    assert body["approved"] == 1
    assert body["already_approved"] == 1


def test_tier_three_source_cannot_be_approved(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    source = db_session.execute(
        select(DataSource).where(DataSource.domain == import_context.domain)
    ).scalar_one()
    source.reliability_tier = 3
    db_session.flush()

    report = _import(client, admin_headers, [_row(import_context)])
    record = _records(db_session)[0]

    decision = client.post(
        f"{API}/{record.id}/decision",
        json={"action": "approve"},
        headers=admin_headers,
    )
    assert decision.status_code == 409, decision.text
    assert "tier 3" in decision.json()["detail"]

    dry = client.post(
        f"{API}/bulk-approve",
        json={"batch_id": report["batch_id"]},
        headers=admin_headers,
    )
    assert dry.status_code == 200, dry.text
    assert dry.json()["approvable"] == 0
    assert [item["code"] for item in dry.json()["skipped"]] == ["source_tier_unpublishable"]

    real = client.post(
        f"{API}/bulk-approve",
        json={"batch_id": report["batch_id"], "dry_run": False},
        headers=admin_headers,
    )
    assert real.status_code == 200, real.text
    assert real.json()["approved"] == 0
    db_session.expire_all()
    assert _status(db_session, record.id) is VerificationStatus.PENDING_REVIEW


def test_inactive_source_cannot_be_approved(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    report = _import(client, admin_headers, [_row(import_context)])
    source = db_session.execute(
        select(DataSource).where(DataSource.domain == import_context.domain)
    ).scalar_one()
    source.is_active = False
    db_session.flush()
    record = _records(db_session)[0]

    decision = client.post(
        f"{API}/{record.id}/decision",
        json={"action": "approve"},
        headers=admin_headers,
    )
    assert decision.status_code == 409, decision.text
    assert "inactive" in decision.json()["detail"]

    bulk = client.post(
        f"{API}/bulk-approve",
        json={"batch_id": report["batch_id"], "dry_run": False},
        headers=admin_headers,
    )
    assert bulk.status_code == 200, bulk.text
    assert bulk.json()["approved"] == 0
    assert [item["code"] for item in bulk.json()["skipped"]] == ["source_inactive"]
    db_session.expire_all()
    assert _status(db_session, record.id) is VerificationStatus.PENDING_REVIEW


def test_reject_requires_a_reason(
    client: TestClient,
    db_session: Session,
    reviewer_headers: dict[str, str],
    admin_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    _import(client, admin_headers, [_row(import_context)])
    record = _records(db_session)[0]

    missing = client.post(
        f"{API}/{record.id}/decision",
        json={"action": "reject"},
        headers=reviewer_headers,
    )
    whitespace = client.post(
        f"{API}/{record.id}/decision",
        json={"action": "reject", "reason": "   "},
        headers=reviewer_headers,
    )

    for response in (missing, whitespace):
        assert response.status_code == 422, response.text
        assert response.headers["content-type"].startswith("application/problem+json")
        assert response.json()["type"] == "urn:admitiq:problem:validation-error"
    db_session.expire_all()
    assert _status(db_session, record.id) is VerificationStatus.PENDING_REVIEW
    assert (
        _count(
            db_session,
            VerificationLog,
            VerificationLog.action == VerificationAction.REJECT,
        )
        == 0
    )

    accepted = client.post(
        f"{API}/{record.id}/decision",
        json={"action": "reject", "reason": "The value does not match the source table."},
        headers=reviewer_headers,
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["verification_status"] == "rejected"
    db_session.expire_all()
    stored = db_session.get(AdmissionRecord, record.id)
    assert stored is not None
    assert stored.verification_status is VerificationStatus.REJECTED
    log = db_session.execute(
        select(VerificationLog).where(VerificationLog.action == VerificationAction.REJECT)
    ).scalar_one()
    assert log.reason == "The value does not match the source table."
    audit = db_session.execute(
        select(AdminAuditLog).where(AdminAuditLog.action == "admission_record.rejected")
    ).scalar_one()
    assert audit.after_state is not None
    assert audit.after_state["reason"] == "The value does not match the source table."


def test_reject_resolves_an_open_conflict(
    client: TestClient,
    db_session: Session,
    reviewer_headers: dict[str, str],
    admin_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    _import(client, admin_headers, [_row(import_context, closing_value="150.5")])
    _import(client, admin_headers, [_row(import_context, closing_value="160.0")])
    conflict = db_session.execute(select(DataConflict)).scalar_one()
    assert conflict.status is ConflictStatus.OPEN
    competing = _record_by_closing(db_session, "160.0000", round_code="R1")

    response = client.post(
        f"{API}/{competing.id}/decision",
        json={"action": "reject", "reason": "The 160 value is a typo in the HTML table."},
        headers=reviewer_headers,
    )

    assert response.status_code == 200, response.text
    db_session.expire_all()
    resolved = db_session.get(DataConflict, conflict.id)
    assert resolved is not None
    assert resolved.status is ConflictStatus.RESOLVED
    assert resolved.resolved_by_id is not None
    assert resolved.resolved_at is not None
    assert resolved.resolution_note is not None
    assert "160 value is a typo" in resolved.resolution_note


def test_approve_is_blocked_while_a_competing_value_exists(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    _import(client, admin_headers, [_row(import_context, closing_value="150.5")])
    _import(client, admin_headers, [_row(import_context, closing_value="160.0")])
    first = _record_by_closing(db_session, "150.5000", round_code="R1")
    competing = _record_by_closing(db_session, "160.0000", round_code="R1")

    blocked = client.post(
        f"{API}/{first.id}/decision", json={"action": "approve"}, headers=admin_headers
    )

    assert blocked.status_code == 409, blocked.text
    body = blocked.json()
    assert body["type"] == "urn:admitiq:problem:conflict"
    assert str(competing.id) in body["detail"]
    assert "Reject the competing value first" in body["detail"]
    db_session.expire_all()
    assert _status(db_session, first.id) is VerificationStatus.PENDING_REVIEW

    rejected = client.post(
        f"{API}/{competing.id}/decision",
        json={"action": "reject", "reason": "Superseded by the corrected table."},
        headers=admin_headers,
    )
    assert rejected.status_code == 200, rejected.text

    approved = client.post(
        f"{API}/{first.id}/decision", json={"action": "approve"}, headers=admin_headers
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["verification_status"] == "approved"


def test_superseded_record_is_a_conflict(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    _import(client, admin_headers, [_row(import_context)])
    record = _records(db_session)[0]
    record.verification_status = VerificationStatus.SUPERSEDED
    db_session.flush()

    response = client.post(
        f"{API}/{record.id}/decision", json={"action": "approve"}, headers=admin_headers
    )

    assert response.status_code == 409
    assert "superseded" in response.json()["detail"].lower()
    db_session.expire_all()
    assert _status(db_session, record.id) is VerificationStatus.SUPERSEDED
    assert (
        _count(
            db_session,
            VerificationLog,
            VerificationLog.action.in_((VerificationAction.APPROVE, VerificationAction.REJECT)),
        )
        == 0
    )


def test_repeating_the_same_decision_is_a_conflict(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    _import(client, admin_headers, [_row(import_context)])
    record = _records(db_session)[0]
    first = client.post(
        f"{API}/{record.id}/decision", json={"action": "approve"}, headers=admin_headers
    )
    assert first.status_code == 200

    repeated = client.post(
        f"{API}/{record.id}/decision", json={"action": "approve"}, headers=admin_headers
    )

    assert repeated.status_code == 409
    assert "already approved" in repeated.json()["detail"]
    assert (
        _count(
            db_session,
            VerificationLog,
            VerificationLog.action == VerificationAction.APPROVE,
        )
        == 1
    )
    assert (
        _count(db_session, AdminAuditLog, AdminAuditLog.action == "admission_record.approved") == 1
    )


def test_students_and_anonymous_callers_are_refused(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    student_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    report = _import(client, admin_headers, [_row(import_context)])
    record = _records(db_session)[0]
    decision_url = f"{API}/{record.id}/decision"
    bulk_url = f"{API}/bulk-approve"
    bulk_body = {"batch_id": report["batch_id"], "dry_run": True}

    student_calls = [
        client.get(API, headers=student_headers),
        client.get(f"{API}/{record.id}", headers=student_headers),
        client.post(decision_url, json={"action": "approve"}, headers=student_headers),
        client.post(bulk_url, json=bulk_body, headers=student_headers),
    ]
    anonymous_calls = [
        client.get(API),
        client.get(f"{API}/{record.id}"),
        client.post(decision_url, json={"action": "approve"}),
        client.post(bulk_url, json=bulk_body),
    ]

    assert [response.status_code for response in student_calls] == [403, 403, 403, 403]
    assert [response.status_code for response in anonymous_calls] == [401, 401, 401, 401]


def test_list_filters_and_batch_id(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    import_context: ImportContext,
    factory: DataFactory,
) -> None:
    other_college = factory.college(code="TEST-OTHER-COL")
    factory.course(other_college, code="TEST-OTHER-CRS")
    batch_one = _import(
        client,
        admin_headers,
        [
            _row(import_context, year="2025", round_code="R1"),
            _row(import_context, year="2026", round_code="R1"),
            _row(
                import_context,
                year="2025",
                round_code="R2",
                college=other_college.code,
                course="TEST-OTHER-CRS",
            ),
        ],
    )
    batch_two = _import(client, admin_headers, [_row(import_context, year="2025", round_code="R3")])
    # Every row of batch one shares one source document (same URL and file hash).
    batch_one_record = db_session.execute(
        select(AdmissionRecord).where(AdmissionRecord.examination_year == 2026)
    ).scalar_one()
    batch_one_document_id = batch_one_record.source_document_id

    cases: list[tuple[dict[str, Any], int]] = [
        ({"admission_system": import_context.system_code}, 4),
        ({"examination_year": 2026}, 1),
        ({"college": import_context.college_code}, 3),
        ({"course": "TEST-OTHER-CRS"}, 1),
        ({"round_code": "R1"}, 2),
        ({"quota_code": "GQ"}, 4),
        ({"category_code": "GEN"}, 4),
        ({"metric_type": "TNEA_CUTOFF_MARK"}, 4),
        ({"verification_status": "pending_review"}, 4),
        ({"source_document_id": str(batch_one_document_id)}, 3),
        ({"batch_id": batch_one["batch_id"]}, 3),
        ({"batch_id": batch_two["batch_id"]}, 1),
    ]
    for params, expected in cases:
        response = client.get(API, params=params, headers=admin_headers)
        assert response.status_code == 200, (params, response.text)
        assert response.headers["X-Total-Count"] == str(expected), params
        assert len(response.json()) == expected, params

    listing = client.get(API, headers=admin_headers).json()
    years = [item["examination_year"] for item in listing]
    assert years == [2026, 2025, 2025, 2025]
    older_ids = [uuid.UUID(item["id"]) for item in listing[1:]]
    assert older_ids == sorted(older_ids)


def test_missing_record_and_empty_batch_are_404(
    client: TestClient,
    admin_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    _import(client, admin_headers, [_row(import_context)])
    unknown = uuid.uuid4()

    read = client.get(f"{API}/{unknown}", headers=admin_headers)
    decision = client.post(
        f"{API}/{unknown}/decision", json={"action": "approve"}, headers=admin_headers
    )
    bulk = client.post(
        f"{API}/bulk-approve", json={"batch_id": str(uuid.uuid4())}, headers=admin_headers
    )

    for response in (read, decision, bulk):
        assert response.status_code == 404, response.text
        assert response.json()["type"] == "urn:admitiq:problem:not-found"


def test_bulk_dry_run_writes_nothing(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    report = _import(
        client,
        admin_headers,
        [
            _row(import_context, round_code="R1", closing_value="150.5"),
            _row(import_context, round_code="R2", closing_value="150.5"),
            _row(import_context, round_code="R2", closing_value="160.0"),
        ],
    )
    assert report["conflicts"] == 1
    before_statuses = _statuses(db_session)
    before_logs = _count(db_session, VerificationLog)
    before_audits = _count(db_session, AdminAuditLog)

    # dry_run is omitted on purpose: the default must protect the data.
    response = client.post(
        f"{API}/bulk-approve",
        json={"batch_id": report["batch_id"]},
        headers=admin_headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["dry_run"] is True
    assert body["rows_total"] == 3
    assert body["approvable"] == 1
    assert body["approved"] == 0
    assert body["already_approved"] == 0
    skipped = {item["record_id"]: item["code"] for item in body["skipped"]}
    assert len(skipped) == 2
    assert set(skipped.values()) == {"competing_value"}

    db_session.expire_all()
    assert _statuses(db_session) == before_statuses
    assert _count(db_session, VerificationLog) == before_logs
    assert _count(db_session, AdminAuditLog) == before_audits


def test_bulk_real_run_approves_eligible_rows_and_reports_each_skip(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    report = _import(
        client,
        admin_headers,
        [
            _row(import_context, round_code="R1", closing_value="150.5"),
            _row(import_context, round_code="R2", closing_value="150.5"),
            _row(import_context, round_code="R2", closing_value="160.0"),
        ],
    )
    clean = db_session.execute(
        select(AdmissionRecord).where(AdmissionRecord.round_code == "R1")
    ).scalar_one()
    first_conflict = _record_by_closing(db_session, "150.5000", round_code="R2")
    second_conflict = _record_by_closing(db_session, "160.0000", round_code="R2")

    response = client.post(
        f"{API}/bulk-approve",
        json={"batch_id": report["batch_id"], "dry_run": False, "reason": "Batch reviewed."},
        headers=admin_headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["rows_total"] == 3
    assert body["approvable"] == 1
    assert body["approved"] == 1
    assert body["already_approved"] == 0
    skipped = {uuid.UUID(item["record_id"]): item["code"] for item in body["skipped"]}
    assert skipped == {first_conflict.id: "competing_value", second_conflict.id: "competing_value"}

    db_session.expire_all()
    assert _status(db_session, clean.id) is VerificationStatus.APPROVED
    assert _status(db_session, first_conflict.id) is VerificationStatus.PENDING_REVIEW
    assert (
        _count(
            db_session,
            VerificationLog,
            VerificationLog.action == VerificationAction.APPROVE,
        )
        == 1
    )
    batch_audit = db_session.execute(
        select(AdminAuditLog).where(AdminAuditLog.action == "admission_record.batch_approved")
    ).scalar_one()
    assert batch_audit.entity_type == "admission_record_import"
    assert str(batch_audit.entity_id) == report["batch_id"]
    assert batch_audit.after_state is not None
    assert batch_audit.after_state["approved"] == 1
    assert batch_audit.after_state["approved_record_ids"] == [str(clean.id)]
    assert batch_audit.after_state["batch_id"] == report["batch_id"]


def test_bulk_continues_when_one_approval_raises_a_review_conflict(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    import_context: ImportContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    report = _import(
        client,
        admin_headers,
        [_row(import_context, round_code="R1"), _row(import_context, round_code="R2")],
    )
    failing = db_session.execute(
        select(AdmissionRecord).where(AdmissionRecord.round_code == "R1")
    ).scalar_one()
    original = review_service._apply_decision

    def flaky(db: Session, record: AdmissionRecord, **kwargs: Any) -> None:
        if record.id == failing.id:
            raise ProblemError("conflict", "Conflict", 409, detail="Simulated review race.")
        original(db, record, **kwargs)

    monkeypatch.setattr(review_service, "_apply_decision", flaky)

    response = client.post(
        f"{API}/bulk-approve",
        json={"batch_id": report["batch_id"], "dry_run": False},
        headers=admin_headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["approved"] == 1
    skipped = {uuid.UUID(item["record_id"]): item["code"] for item in body["skipped"]}
    assert skipped == {failing.id: "review_conflict"}
    db_session.expire_all()
    assert _status(db_session, failing.id) is VerificationStatus.PENDING_REVIEW


def test_bulk_rerun_skips_approved_and_rejected_records(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    report = _import(
        client,
        admin_headers,
        [
            _row(import_context, round_code="R1", closing_value="150.5"),
            _row(import_context, round_code="R2", closing_value="150.5"),
            _row(import_context, round_code="R2", closing_value="160.0"),
        ],
    )
    first_conflict = _record_by_closing(db_session, "150.5000", round_code="R2")
    second_conflict = _record_by_closing(db_session, "160.0000", round_code="R2")

    first = client.post(
        f"{API}/bulk-approve",
        json={"batch_id": report["batch_id"], "dry_run": False},
        headers=admin_headers,
    )
    assert first.status_code == 200

    rejected = client.post(
        f"{API}/{first_conflict.id}/decision",
        json={"action": "reject", "reason": "Duplicate of the 160 value's source table."},
        headers=admin_headers,
    )
    assert rejected.status_code == 200, rejected.text

    second = client.post(
        f"{API}/bulk-approve",
        json={"batch_id": report["batch_id"], "dry_run": False},
        headers=admin_headers,
    )

    assert second.status_code == 200, second.text
    body = second.json()
    assert body["already_approved"] == 1
    assert body["approved"] == 1
    skipped = {uuid.UUID(item["record_id"]): item["code"] for item in body["skipped"]}
    clean = db_session.execute(
        select(AdmissionRecord).where(AdmissionRecord.round_code == "R1")
    ).scalar_one()
    assert skipped == {
        clean.id: "already_approved",
        first_conflict.id: "status_not_reviewable",
    }
    db_session.expire_all()
    assert _status(db_session, second_conflict.id) is VerificationStatus.APPROVED


def test_two_competing_values_in_one_batch_are_never_both_approved(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    report = _import(
        client,
        admin_headers,
        [
            _row(import_context, round_code="R9", closing_value="150.5"),
            _row(import_context, round_code="R9", closing_value="160.0"),
        ],
    )
    assert report["conflicts"] == 1

    dry = client.post(
        f"{API}/bulk-approve", json={"batch_id": report["batch_id"]}, headers=admin_headers
    )
    real = client.post(
        f"{API}/bulk-approve",
        json={"batch_id": report["batch_id"], "dry_run": False},
        headers=admin_headers,
    )

    assert dry.status_code == 200 and real.status_code == 200
    assert dry.json()["approvable"] == 0
    assert real.json()["approved"] == 0
    assert {item["code"] for item in real.json()["skipped"]} == {"competing_value"}
    db_session.expire_all()
    assert {record.verification_status for record in _records(db_session)} == {
        VerificationStatus.PENDING_REVIEW
    }


def test_import_never_approves(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    _import(
        client,
        admin_headers,
        [
            _row(import_context, round_code="R1"),
            _row(import_context, round_code="R2"),
        ],
    )

    assert all(
        record.verification_status is VerificationStatus.PENDING_REVIEW
        for record in _records(db_session)
    )
    approved = client.get(API, params={"verification_status": "approved"}, headers=admin_headers)
    assert approved.status_code == 200
    assert approved.json() == []
    assert (
        db_session.execute(
            select(AdminAuditLog.action).where(
                AdminAuditLog.action.in_(
                    (
                        "admission_record.approved",
                        "admission_record.rejected",
                        "admission_record.batch_approved",
                    )
                )
            )
        ).first()
        is None
    )


def test_skip_codes_match_the_documented_contract() -> None:
    assert set(get_args(SkipCode)) == {
        "status_not_reviewable",
        "already_approved",
        "already_verified",
        "source_tier_unpublishable",
        "source_inactive",
        "competing_value",
        "review_conflict",
        "database_rejected",
    }
