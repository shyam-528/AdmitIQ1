"""Lookup helpers that validate path ids and foreign keys used by writes.

A missing resource addressed by the URL is a 404; a body field pointing at a
row that does not exist (or a campus that belongs to another college) is a 422
"invalid-reference" problem.
"""

from __future__ import annotations

import uuid
from typing import NoReturn

from sqlalchemy.orm import Session

from app.core.problems import ProblemError
from app.db.models import (
    AdmissionSystem,
    BranchTaxonomy,
    Campus,
    College,
    Course,
    SourceDocument,
)
from app.db.models.base import Base


def not_found(detail: str) -> NoReturn:
    """Raise a 404 problem for a missing (or not visible) resource."""
    raise ProblemError("not-found", "Not Found", 404, detail=detail)


def get_or_404[T: Base](db: Session, model: type[T], entity_id: uuid.UUID, label: str) -> T:
    """Return the row with ``entity_id`` or raise a 404 problem."""
    row = db.get(model, entity_id)
    if row is None:
        not_found(f"{label} {entity_id} was not found.")
    return row


def invalid_reference(detail: str) -> NoReturn:
    """Raise a 422 problem for a body field that references unknown data."""
    raise ProblemError("invalid-reference", "Unprocessable Entity", 422, detail=detail)


def conflict(detail: str) -> NoReturn:
    """Raise a 409 problem for a uniqueness or state conflict."""
    raise ProblemError("conflict", "Conflict", 409, detail=detail)


def require_college(db: Session, college_id: uuid.UUID) -> College:
    college = db.get(College, college_id)
    if college is None:
        invalid_reference(f"College {college_id} does not exist.")
    return college


def require_campus(db: Session, campus_id: uuid.UUID) -> Campus:
    campus = db.get(Campus, campus_id)
    if campus is None:
        invalid_reference(f"Campus {campus_id} does not exist.")
    return campus


def require_campus_of_college(db: Session, campus_id: uuid.UUID, college_id: uuid.UUID) -> Campus:
    campus = require_campus(db, campus_id)
    if campus.college_id != college_id:
        invalid_reference(f"Campus {campus_id} does not belong to college {college_id}.")
    return campus


def require_course(db: Session, course_id: uuid.UUID) -> Course:
    course = db.get(Course, course_id)
    if course is None:
        invalid_reference(f"Course {course_id} does not exist.")
    return course


def require_course_of_college(db: Session, course_id: uuid.UUID, college_id: uuid.UUID) -> Course:
    course = require_course(db, course_id)
    if course.college_id != college_id:
        invalid_reference(f"Course {course_id} does not belong to college {college_id}.")
    return course


def require_admission_system(db: Session, admission_system_id: uuid.UUID) -> AdmissionSystem:
    system = db.get(AdmissionSystem, admission_system_id)
    if system is None:
        invalid_reference(f"Admission system {admission_system_id} does not exist.")
    return system


def require_branch(db: Session, branch_id: uuid.UUID) -> BranchTaxonomy:
    branch = db.get(BranchTaxonomy, branch_id)
    if branch is None:
        invalid_reference(f"Branch {branch_id} does not exist.")
    return branch


def require_source_document(db: Session, source_document_id: uuid.UUID) -> SourceDocument:
    document = db.get(SourceDocument, source_document_id)
    if document is None:
        invalid_reference(f"Source document {source_document_id} does not exist.")
    return document
