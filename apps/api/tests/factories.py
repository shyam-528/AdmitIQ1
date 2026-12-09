"""Synthetic data builders for API tests.

Every row is obviously fake ("Test ...") and flagged ``is_synthetic=True``
where the model has that column. Codes default to random suffixes so one test
can create many rows without violating unique constraints; pass explicit codes
when a test filters on them.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from app.db.models import (
    AdmissionSystem,
    BranchTaxonomy,
    Campus,
    College,
    CollegeAlias,
    CounsellingRound,
    Course,
    DataSource,
    EligibilityRule,
    Examination,
    FeeStructure,
    PlacementStatistics,
    SourceDocument,
)
from app.db.models.enums import (
    CrawlPolicy,
    ExtractionMethod,
    FeeType,
    FetchMethod,
    RobotsDecision,
    SourceDocumentStatus,
    SourceType,
    VerificationStatus,
)
from app.services.sourced import compute_content_hash


def token() -> str:
    """Short random suffix for unique codes and names."""
    return uuid.uuid4().hex[:8].upper()


class DataFactory:
    """Create synthetic rows in the test transaction."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def _add[T](self, row: T) -> T:
        self.session.add(row)
        self.session.flush()
        return row

    def admission_system(
        self, *, code: str | None = None, name: str | None = None
    ) -> AdmissionSystem:
        suffix = token()
        return self._add(
            AdmissionSystem(
                code=code or f"SYS-{suffix}",
                name=name or f"Test Admission System {suffix}",
            )
        )

    def examination(
        self, admission_system: AdmissionSystem, *, code: str | None = None, name: str | None = None
    ) -> Examination:
        suffix = token()
        return self._add(
            Examination(
                admission_system_id=admission_system.id,
                code=code or f"EXM-{suffix}",
                name=name or f"Test Examination {suffix}",
            )
        )

    def branch(self, *, code: str | None = None, name: str | None = None) -> BranchTaxonomy:
        suffix = token()
        return self._add(
            BranchTaxonomy(code=code or f"BR-{suffix}", name=name or f"Test Branch {suffix}")
        )

    def data_source(
        self,
        *,
        domain: str | None = None,
        source_type: SourceType = SourceType.OFFICIAL_AUTHORITY,
    ) -> DataSource:
        suffix = token()
        return self._add(
            DataSource(
                domain=domain or f"test-{suffix.lower()}.example.test",
                name=f"Test Source {suffix}",
                source_type=source_type,
                reliability_tier=1,
                crawl_policy=CrawlPolicy.ALLOWED,
                fetch_method=FetchMethod.STATIC,
            )
        )

    def source_document(
        self, *, data_source: DataSource | None = None, url: str | None = None
    ) -> SourceDocument:
        source = data_source or self.data_source()
        suffix = token()
        return self._add(
            SourceDocument(
                data_source_id=source.id,
                url=url or f"https://{source.domain}/documents/{suffix}.pdf",
                mime_type="application/pdf",
                title=f"Test Source Document {suffix}",
                status=SourceDocumentStatus.FETCHED,
                robots_decision=RobotsDecision.ALLOWED,
                fetched_at=datetime.now(UTC),
            )
        )

    def college(
        self,
        *,
        code: str | None = None,
        name: str | None = None,
        short_name: str | None = None,
        ownership: str | None = None,
        is_active: bool = True,
        source_document: SourceDocument | None = None,
    ) -> College:
        suffix = token()
        return self._add(
            College(
                code=code or f"COL-{suffix}",
                name=name or f"Test Institute of Technology {suffix}",
                short_name=short_name,
                ownership=ownership,
                is_active=is_active,
                is_synthetic=True,
                source_document_id=source_document.id if source_document else None,
            )
        )

    def college_alias(self, college: College, alias: str) -> CollegeAlias:
        return self._add(CollegeAlias(college_id=college.id, alias=alias, is_verified=True))

    def campus(
        self,
        college: College,
        *,
        code: str | None = None,
        name: str | None = None,
        city: str | None = None,
        state: str | None = None,
        facilities: list[str] | None = None,
    ) -> Campus:
        suffix = token()
        return self._add(
            Campus(
                college_id=college.id,
                code=code or f"CMP-{suffix}",
                name=name or f"Test Campus {suffix}",
                city=city,
                state=state,
                facilities=facilities,
                is_synthetic=True,
            )
        )

    def course(
        self,
        college: College,
        *,
        campus: Campus | None = None,
        admission_system: AdmissionSystem | None = None,
        branch: BranchTaxonomy | None = None,
        code: str | None = None,
        name: str | None = None,
        degree_level: str | None = None,
        is_active: bool = True,
    ) -> Course:
        suffix = token()
        return self._add(
            Course(
                college_id=college.id,
                campus_id=campus.id if campus else None,
                admission_system_id=admission_system.id if admission_system else None,
                branch_id=branch.id if branch else None,
                code=code or f"CRS-{suffix}",
                name=name or f"Test Course {suffix}",
                degree_level=degree_level,
                is_active=is_active,
                is_synthetic=True,
            )
        )

    def placement_statistic(
        self,
        college: College,
        *,
        source_document: SourceDocument | None = None,
        year: int = 2025,
        statistic: str = "median_package",
        value: Decimal = Decimal("800000.00"),
    ) -> PlacementStatistics:
        document = source_document or self.source_document()
        return self._add(
            PlacementStatistics(
                college_id=college.id,
                year=year,
                statistic=statistic,
                value=value,
                unit="INR",
                source_document_id=document.id,
                is_synthetic=True,
            )
        )

    def fee(
        self,
        college: College,
        *,
        source_document: SourceDocument | None = None,
        campus: Campus | None = None,
        course: Course | None = None,
        admission_system: AdmissionSystem | None = None,
        academic_year: int = 2025,
        fee_type: FeeType = FeeType.TUITION,
        amount: Decimal = Decimal("100000.00"),
        verification_status: VerificationStatus = VerificationStatus.PENDING_REVIEW,
        supersedes_id: uuid.UUID | None = None,
    ) -> FeeStructure:
        document = source_document or self.source_document()
        row = FeeStructure(
            college_id=college.id,
            campus_id=campus.id if campus else None,
            course_id=course.id if course else None,
            admission_system_id=admission_system.id if admission_system else None,
            academic_year=academic_year,
            fee_type=fee_type,
            amount=amount,
            extraction_method=ExtractionMethod.MANUAL,
            source_document_id=document.id,
            verification_status=verification_status,
            supersedes_id=supersedes_id,
            is_synthetic=True,
            raw_row={"fixture": True},
        )
        row.content_hash = compute_content_hash(row)
        return self._add(row)

    def eligibility_rule(
        self,
        admission_system: AdmissionSystem,
        *,
        source_document: SourceDocument | None = None,
        college: College | None = None,
        course: Course | None = None,
        examination_year: int = 2025,
        rule_code: str = "MIN_AGGREGATE",
        verification_status: VerificationStatus = VerificationStatus.PENDING_REVIEW,
    ) -> EligibilityRule:
        document = source_document or self.source_document()
        row = EligibilityRule(
            admission_system_id=admission_system.id,
            examination_year=examination_year,
            college_id=college.id if college else None,
            course_id=course.id if course else None,
            rule_code=rule_code,
            description="Test eligibility rule",
            rule_value={"minimum": 60},
            source_document_id=document.id,
            extraction_method=ExtractionMethod.MANUAL,
            verification_status=verification_status,
            is_synthetic=True,
            raw_row={"fixture": True},
        )
        row.content_hash = compute_content_hash(row)
        return self._add(row)

    def counselling_round(
        self,
        admission_system: AdmissionSystem,
        *,
        source_document: SourceDocument | None = None,
        examination_year: int = 2025,
        round_code: str = "ROUND-1",
        verification_status: VerificationStatus = VerificationStatus.PENDING_REVIEW,
    ) -> CounsellingRound:
        document = source_document or self.source_document()
        row = CounsellingRound(
            admission_system_id=admission_system.id,
            examination_year=examination_year,
            round_code=round_code,
            round_name=f"Test Round {round_code}",
            counselling_authority="Test Counselling Authority",
            starts_at=datetime(2025, 6, 1, tzinfo=UTC),
            ends_at=datetime(2025, 6, 10, tzinfo=UTC),
            source_document_id=document.id,
            verification_status=verification_status,
            is_synthetic=True,
            raw_row={"fixture": True},
        )
        row.content_hash = compute_content_hash(row)
        return self._add(row)


def bearer(token_value: str) -> dict[str, str]:
    """Authorization header for a minted token."""
    return {"Authorization": f"Bearer {token_value}"}
