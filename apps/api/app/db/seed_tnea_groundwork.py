"""Seed the TNEA groundwork from the official TNEA documents.

Run it from ``apps/api`` (or pass a session to :func:`seed_tnea_groundwork`):

    python -m app.db.seed_tnea_groundwork --source-dir <dir with the six PDFs>

The source directory must hold the official PDFs fetched from
``tneaonline.org``::

    brochure_2026.pdf                     TNEA 2026 Information Brochure
    brochure_2025.pdf                     TNEA 2025 Information Brochure
    TNEA_Tentative_Schedule_2026.pdf       TNEA 2026 counselling schedule
    TNEA_Tent_Schedule_2025.pdf           TNEA 2025 counselling schedule
    TNEASchedule_2024.pdf                 TNEA 2024 counselling schedule
    8_TNEA_2024_Counselling_procedure.pdf TNEA 2024 counselling procedure

What it does:

* copies each PDF into private local storage under
  ``<LOCAL_STORAGE_DIR>/tnea/<year>/<sha256 prefix>/<file name>`` and records its
  SHA-256, so a changed document never overwrites the old file;
* create-or-reuses the TNEA admission system, its examination, the
  ``tneaonline.org`` data source and one ``source_documents`` row per PDF;
* inserts versioned ``eligibility_rules`` for 2025 and 2026 from the two
  brochures, always ``pending_review`` with a source document and page;
* inserts the seven TNEA communal ``category_codes`` with
  ``needs_verification`` true, sourced from the 2026 brochure;
* inserts ``counselling_rounds`` (rounds 1-3) for 2024, 2025 and 2026;
* inserts the four TNEA allocation-stream ``quota_codes`` (GENERAL, GOVT_7_5,
  VOCATIONAL, GOVT_VOCATIONAL) with ``needs_verification`` true. Their
  ``canonical_label`` is the exact table-heading wording printed in the 2026
  counselling schedule, never a paraphrase.

The script is idempotent: every row is looked up by its natural identity and
reused, so re-running it changes nothing. Rule content that differs from a
stored version is appended as a new version and the old one is marked
``superseded`` (history stays append-only). Round dates are deliberately left
NULL: each round table row lists several distinct date ranges (choice filling,
tentative allotment, confirmation, provisional allotment, upward movement,
joining/reporting), so no single start/end is unambiguous.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import (
    AdmissionSystem,
    CategoryCode,
    CounsellingRound,
    DataSource,
    EligibilityRule,
    Examination,
    QuotaCode,
    SourceDocument,
)
from app.db.models.enums import (
    CrawlPolicy,
    ExtractionMethod,
    FetchMethod,
    RobotsDecision,
    SourceDocumentStatus,
    SourceType,
    VerificationStatus,
)
from app.db.session import get_session_factory

SYSTEM_CODE = "TNEA"
SYSTEM_NAME = "Tamil Nadu Engineering Admissions"
OFFICIAL_URL = "https://www.tneaonline.org"
SOURCE_DOMAIN = "tneaonline.org"
SOURCE_NAME = "TNEA Official Portal"
AUTHORITY = "Directorate of Technical Education, Tamil Nadu"
BROCHURE_2026 = "brochure_2026.pdf"
BROCHURE_2025 = "brochure_2025.pdf"
ROUND_CODES = (("ROUND_1", "Round 1"), ("ROUND_2", "Round 2"), ("ROUND_3", "Round 3"))
ROUND_YEARS = (2024, 2025, 2026)
DOCUMENT_MIME_TYPE = "application/pdf"
CONTENT_HASH_LENGTH = 16


class SeedError(Exception):
    """A user-facing seed failure (missing documents, conflicting stored content)."""


@dataclass(frozen=True)
class DocumentSpec:
    """One official PDF, where it came from and which counselling year it covers."""

    year: int
    filename: str
    url: str
    title: str


DOCUMENTS: tuple[DocumentSpec, ...] = (
    DocumentSpec(
        year=2026,
        filename=BROCHURE_2026,
        url="https://static.tneaonline.org/docs/2_Information_Brochure_2026.pdf",
        title="TNEA 2026 Information Brochure",
    ),
    DocumentSpec(
        year=2025,
        filename=BROCHURE_2025,
        url="https://static.tneaonline.org/docs/2_Information_Brochure.pdf",
        title="TNEA 2025 Information Brochure",
    ),
    DocumentSpec(
        year=2026,
        filename="TNEA_Tentative_Schedule_2026.pdf",
        url="https://static.tneaonline.org/docs/TNEA_Tentative_Schedule_2026.pdf",
        title="TNEA 2026 Tentative Counselling Schedule",
    ),
    DocumentSpec(
        year=2025,
        filename="TNEA_Tent_Schedule_2025.pdf",
        url="https://static.tneaonline.org/docs/TNEA_Tent_Schedule_2025.pdf",
        title="TNEA 2025 Tentative Counselling Schedule",
    ),
    DocumentSpec(
        year=2024,
        filename="TNEASchedule_2024.pdf",
        url="https://static.tneaonline.org/docs/TNEASchedule_2024.pdf",
        title="TNEA 2024 Counselling Schedule",
    ),
    DocumentSpec(
        year=2024,
        filename="8_TNEA_2024_Counselling_procedure.pdf",
        url="https://static.tneaonline.org/docs/8_TNEA_2024_Counselling_procedure.pdf",
        title="TNEA 2024 Counselling Procedure",
    ),
)

SCHEDULE_DOCUMENTS: dict[int, str] = {
    2024: "TNEASchedule_2024.pdf",
    2025: "TNEA_Tent_Schedule_2025.pdf",
    2026: "TNEA_Tentative_Schedule_2026.pdf",
}


@dataclass(frozen=True)
class RuleSpec:
    """A versioned eligibility rule transcribed from an official brochure."""

    rule_code: str
    description: str
    rule_value: dict[str, Any]
    source_page: str


RULES: tuple[RuleSpec, ...] = (
    RuleSpec(
        rule_code="TNEA_CUTOFF_FORMULA",
        description=(
            "TNEA cutoff mark out of 200: Mathematics 100, Physics 50 and Chemistry 50, "
            "after normalising each subject to the Tamil Nadu State Board pattern."
        ),
        rule_value={
            "maximum_total": 200,
            "subject_maxima": {"mathematics": 100, "physics": 50, "chemistry": 50},
            "normalised_subject_max": 100,
            "weights": {"mathematics": 1.0, "physics": 0.5, "chemistry": 0.5},
            "rounding": "not specified in the official document",
            "published_aggregate_decimals": 3,
            "notes": (
                "Applies after board normalisation to the Tamil Nadu State Board pattern; "
                "inputs are normalised marks out of 100 per subject."
            ),
        },
        source_page="9, 12",
    ),
    RuleSpec(
        rule_code="TNEA_NORMALISATION",
        description=(
            "Marks from other boards are equated with the Tamil Nadu State Board "
            "pattern by normalisation before the cutoff is computed."
        ),
        rule_value={
            "method": "equate subject marks to Tamil Nadu State Board pattern",
            "example": "(60/90)*100 = 66.66%",
        },
        source_page="9",
    ),
    RuleSpec(
        rule_code="TNEA_INTER_SE_MERIT",
        description="Tie-break order used when candidates have the same TNEA cutoff mark.",
        rule_value={
            "order": [
                "mathematics_percentage",
                "physics_percentage",
                "optional_subject_percentage",
                "total_12th_percentage",
                "date_of_birth_elder_first",
                "random_number_higher_first",
            ]
        },
        source_page="9",
    ),
    RuleSpec(
        rule_code="TNEA_MINIMUM_ELIGIBILITY",
        description=(
            "Minimum +2 average in Mathematics, Physics and Chemistry required to apply, "
            "by communal category."
        ),
        rule_value={
            "pcm_average_percent": {
                "OC": 45.0,
                "BC": 40.0,
                "BCM": 40.0,
                "MBC_DNC": 40.0,
                "SC": 40.0,
                "SCA": 40.0,
                "ST": 40.0,
            },
            "rounding": (
                "rounding of marks and normalised marks is not considered for minimum eligibility"
            ),
        },
        source_page="2",
    ),
)


@dataclass(frozen=True)
class CategorySpec:
    """A communal category code with its official reservation percentage."""

    code: str
    label: str
    aliases: tuple[str, ...]
    reservation_percent: str


CATEGORIES: tuple[CategorySpec, ...] = (
    CategorySpec("OC", "Open Competition", ("OC",), "31.00"),
    CategorySpec("BC", "Backward Class", ("BC",), "26.50"),
    CategorySpec(
        "BCM",
        "Backward Class Muslim",
        ("BCM", "BC Muslim", "BCM (BC Muslim)"),
        "3.50",
    ),
    CategorySpec(
        "MBC_DNC",
        "Most Backward Class and Denotified Communities",
        ("MBC & DNC", "MBC&DNC"),
        "20.00",
    ),
    CategorySpec("SC", "Scheduled Caste", ("SC",), "15.00"),
    CategorySpec("SCA", "Scheduled Caste Arunthathiyars", ("SCA",), "3.00"),
    CategorySpec("ST", "Scheduled Tribes", ("ST",), "1.00"),
)
CATEGORY_SOURCE_PAGE = "3"


@dataclass(frozen=True)
class QuotaSpec:
    """One TNEA allocation stream, with its exact official wording."""

    code: str
    label: str
    aliases: tuple[str, ...]
    description: str
    source_page: str


# ``canonical_label`` is copied verbatim from the 2026 counselling schedule
# (never paraphrased): GENERAL is the heading of the first rank table, and the
# other three are the rank-table headings on the pages after it. The schedule
# never prints a collective label for the four streams; GOVT_7_5 and
# GOVT_VOCATIONAL are the government-school (7.5% reservation) versions of the
# Academic and Vocational streams.
QUOTAS: tuple[QuotaSpec, ...] = (
    QuotaSpec(
        code="GENERAL",
        label="GENERAL RANK",
        aliases=("Academic",),
        description=(
            "Allocation stream: general counselling for candidates who studied the "
            "HSC Academic stream. The schedule calls it 'Academic' in the General "
            "Counseling list and heads its rank table 'GENERAL RANK'; the brochure "
            "says 'HSC (Academic: both +1 and +2)'. Source: TNEA 2026 Tentative "
            "Counselling Schedule, pp.1 and 4."
        ),
        source_page="4",
    ),
    QuotaSpec(
        code="GOVT_7_5",
        label="GOVT GENERAL RANK",
        aliases=("Govt. School 7.5% Category",),
        description=(
            "Allocation stream: counselling for Government School students under the "
            "7.5% reservation (Academic stream). The schedule calls it 'Govt. School "
            "7.5% Category' in the General Counseling list and heads its rank table "
            "'GOVT GENERAL RANK'; the brochure says '7.5% reservation for Government "
            "School Students'. Source: TNEA 2026 Tentative Counselling Schedule, "
            "pp.1 and 5."
        ),
        source_page="5",
    ),
    QuotaSpec(
        code="VOCATIONAL",
        label="VOCATIONAL GENERAL RANK",
        aliases=(),
        description=(
            "Allocation stream: general counselling for candidates who studied the "
            "HSC Vocational stream. The schedule heads its rank table 'VOCATIONAL "
            "GENERAL RANK' and lists 'Vocational' in the General Counseling list; the "
            "brochure says 'HSC (Vocational Subject: both +1 and+2)'. Source: TNEA "
            "2026 Tentative Counselling Schedule, pp.1 and 6."
        ),
        source_page="6",
    ),
    QuotaSpec(
        code="GOVT_VOCATIONAL",
        label="GOVT VOCATIONAL GENERAL RANK",
        aliases=(),
        description=(
            "Allocation stream: counselling for Government School students under the "
            "7.5% reservation (Vocational stream). The schedule heads its rank table "
            "'GOVT VOCATIONAL GENERAL RANK'; it has no separate entry in the General "
            "Counseling list. Source: TNEA 2026 Tentative Counselling Schedule, p.7."
        ),
        source_page="7",
    ),
)


@dataclass
class SeedSummary:
    """Created versus reused rows for each seeded entity."""

    admission_systems_created: int = 0
    admission_systems_reused: int = 0
    examinations_created: int = 0
    examinations_reused: int = 0
    data_sources_created: int = 0
    data_sources_reused: int = 0
    documents_created: int = 0
    documents_reused: int = 0
    eligibility_rules_created: int = 0
    eligibility_rules_reused: int = 0
    eligibility_rules_superseded: int = 0
    category_codes_created: int = 0
    category_codes_reused: int = 0
    counselling_rounds_created: int = 0
    counselling_rounds_reused: int = 0
    quota_codes_created: int = 0
    quota_codes_reused: int = 0

    def render(self) -> str:
        """Human-readable summary printed by the CLI."""
        rows = (
            ("admission_systems", self.admission_systems_created, self.admission_systems_reused),
            ("examinations", self.examinations_created, self.examinations_reused),
            ("data_sources", self.data_sources_created, self.data_sources_reused),
            ("source_documents", self.documents_created, self.documents_reused),
            (
                "eligibility_rules",
                self.eligibility_rules_created,
                self.eligibility_rules_reused,
            ),
            ("category_codes", self.category_codes_created, self.category_codes_reused),
            ("counselling_rounds", self.counselling_rounds_created, self.counselling_rounds_reused),
            ("quota_codes", self.quota_codes_created, self.quota_codes_reused),
        )
        lines = ["TNEA groundwork seed complete"]
        for label, created, reused in rows:
            lines.append(f"  {label:<22} created={created} reused={reused}")
        if self.eligibility_rules_superseded:
            lines.append(f"  superseded rule versions: {self.eligibility_rules_superseded}")
        lines.append(
            "  quota_codes: the four TNEA allocation streams are seeded "
            "needs_verification, awaiting owner confirmation."
        )
        return "\n".join(lines)


def _canonical_json(value: Any) -> str:
    """Stable JSON text so equal content always hashes the same."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _storage_key(spec: DocumentSpec, content_hash: str) -> str:
    """Content-addressed private key: a changed document gets a new path."""
    return f"tnea/{spec.year}/{content_hash[:CONTENT_HASH_LENGTH]}/{spec.filename}"


def _archive_document(
    spec: DocumentSpec, *, source_dir: Path, storage_dir: Path
) -> tuple[str, int]:
    """Copy one PDF into private storage (once) and return (sha256, size)."""
    source = source_dir / spec.filename
    content_hash = _sha256_file(source)
    destination = storage_dir / _storage_key(spec, content_hash)
    if destination.exists():
        if _sha256_file(destination) != content_hash:
            raise SeedError(
                f"Stored file {destination} does not match the source document {source}."
            )
    else:
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
    return content_hash, source.stat().st_size


def _get_or_create_system(session: Session, summary: SeedSummary) -> AdmissionSystem:
    system = session.execute(
        select(AdmissionSystem).where(AdmissionSystem.code == SYSTEM_CODE)
    ).scalar_one_or_none()
    if system is not None:
        summary.admission_systems_reused += 1
        return system
    system = AdmissionSystem(code=SYSTEM_CODE, name=SYSTEM_NAME, official_url=OFFICIAL_URL)
    session.add(system)
    session.flush()
    summary.admission_systems_created += 1
    return system


def _get_or_create_examination(
    session: Session, *, system: AdmissionSystem, summary: SeedSummary
) -> Examination:
    examination = session.execute(
        select(Examination).where(
            Examination.admission_system_id == system.id,
            Examination.code == SYSTEM_CODE,
        )
    ).scalar_one_or_none()
    if examination is not None:
        summary.examinations_reused += 1
        return examination
    examination = Examination(
        admission_system_id=system.id,
        code=SYSTEM_CODE,
        name="TNEA Merit",
        conducting_body=AUTHORITY,
        official_url=OFFICIAL_URL,
    )
    session.add(examination)
    session.flush()
    summary.examinations_created += 1
    return examination


def _get_or_create_data_source(
    session: Session, *, system: AdmissionSystem, summary: SeedSummary
) -> DataSource:
    data_source = session.execute(
        select(DataSource).where(func.lower(DataSource.domain) == SOURCE_DOMAIN)
    ).scalar_one_or_none()
    if data_source is not None:
        summary.data_sources_reused += 1
        return data_source
    data_source = DataSource(
        domain=SOURCE_DOMAIN,
        name=SOURCE_NAME,
        base_url=OFFICIAL_URL,
        admission_system_id=system.id,
        source_type=SourceType.OFFICIAL_AUTHORITY,
        reliability_tier=1,
        crawl_policy=CrawlPolicy.ALLOWED,
        fetch_method=FetchMethod.STATIC,
    )
    session.add(data_source)
    session.flush()
    summary.data_sources_created += 1
    return data_source


def _get_or_create_documents(
    session: Session,
    *,
    data_source: DataSource,
    source_dir: Path,
    storage_dir: Path,
    now: datetime,
    summary: SeedSummary,
) -> dict[str, SourceDocument]:
    """Archive and register every PDF; returns rows keyed by file name."""
    documents: dict[str, SourceDocument] = {}
    for spec in DOCUMENTS:
        content_hash, file_size = _archive_document(
            spec, source_dir=source_dir, storage_dir=storage_dir
        )
        document = (
            session.execute(
                select(SourceDocument).where(
                    SourceDocument.data_source_id == data_source.id,
                    SourceDocument.url == spec.url,
                    SourceDocument.content_hash == content_hash,
                )
            )
            .scalars()
            .first()
        )
        if document is not None:
            summary.documents_reused += 1
        else:
            document = SourceDocument(
                data_source_id=data_source.id,
                url=spec.url,
                content_hash=content_hash,
                mime_type=DOCUMENT_MIME_TYPE,
                title=spec.title,
                file_size_bytes=file_size,
                storage_key=_storage_key(spec, content_hash),
                status=SourceDocumentStatus.FETCHED,
                robots_decision=RobotsDecision.ALLOWED,
                fetched_at=now,
            )
            session.add(document)
            session.flush()
            summary.documents_created += 1
        documents[spec.filename] = document
    return documents


def _rule_content_hash(spec: RuleSpec, *, year: int, source_document_id: uuid.UUID) -> str:
    return _sha256_text(
        _canonical_json(
            {
                "admission_system": SYSTEM_CODE,
                "examination_year": year,
                "rule_code": spec.rule_code,
                "rule_value": spec.rule_value,
                "source_document_id": str(source_document_id),
                "source_page": spec.source_page,
            }
        )
    )


def _seed_rules(
    session: Session,
    *,
    system: AdmissionSystem,
    documents: dict[str, SourceDocument],
    summary: SeedSummary,
) -> None:
    brochures = {2025: BROCHURE_2025, 2026: BROCHURE_2026}
    for year, filename in brochures.items():
        document = documents[filename]
        for spec in RULES:
            content_hash = _rule_content_hash(spec, year=year, source_document_id=document.id)
            existing = (
                session.execute(
                    select(EligibilityRule)
                    .where(
                        EligibilityRule.admission_system_id == system.id,
                        EligibilityRule.examination_year == year,
                        EligibilityRule.rule_code == spec.rule_code,
                    )
                    .order_by(EligibilityRule.created_at.desc(), EligibilityRule.id)
                )
                .scalars()
                .all()
            )
            current = [
                rule
                for rule in existing
                if rule.verification_status != VerificationStatus.SUPERSEDED
            ]
            if any(rule.content_hash == content_hash for rule in current):
                summary.eligibility_rules_reused += 1
                continue
            latest = current[0] if current else (existing[0] if existing else None)
            if latest is not None:
                latest.verification_status = VerificationStatus.SUPERSEDED
                summary.eligibility_rules_superseded += 1
            session.add(
                EligibilityRule(
                    admission_system_id=system.id,
                    examination_year=year,
                    rule_code=spec.rule_code,
                    description=spec.description,
                    rule_value=spec.rule_value,
                    source_document_id=document.id,
                    source_page=spec.source_page,
                    extraction_method=ExtractionMethod.MANUAL,
                    verification_status=VerificationStatus.PENDING_REVIEW,
                    supersedes_id=latest.id if latest is not None else None,
                    is_synthetic=False,
                    content_hash=content_hash,
                    raw_row={
                        "source_url": document.url,
                        "source_page": spec.source_page,
                        "rule_code": spec.rule_code,
                        "examination_year": year,
                    },
                )
            )
            session.flush()
            summary.eligibility_rules_created += 1


def _seed_categories(
    session: Session,
    *,
    system: AdmissionSystem,
    brochure: SourceDocument,
    summary: SeedSummary,
) -> None:
    for spec in CATEGORIES:
        category = session.execute(
            select(CategoryCode).where(
                CategoryCode.admission_system_id == system.id,
                CategoryCode.code == spec.code,
            )
        ).scalar_one_or_none()
        if category is not None:
            summary.category_codes_reused += 1
            continue
        session.add(
            CategoryCode(
                admission_system_id=system.id,
                code=spec.code,
                canonical_label=spec.label,
                aliases=list(spec.aliases),
                description=(
                    f"Reservation {spec.reservation_percent}% of seats "
                    f"(TNEA 2026 Information Brochure, printed p.{CATEGORY_SOURCE_PAGE})."
                ),
                needs_verification=True,
                source_document_id=brochure.id,
                source_page=CATEGORY_SOURCE_PAGE,
            )
        )
        session.flush()
        summary.category_codes_created += 1


def _seed_quotas(
    session: Session,
    *,
    system: AdmissionSystem,
    schedule: SourceDocument,
    summary: SeedSummary,
) -> None:
    """Create-or-reuse the four TNEA allocation streams; never overwrite a row."""
    for spec in QUOTAS:
        quota = session.execute(
            select(QuotaCode).where(
                QuotaCode.admission_system_id == system.id,
                QuotaCode.code == spec.code,
            )
        ).scalar_one_or_none()
        if quota is not None:
            summary.quota_codes_reused += 1
            continue
        session.add(
            QuotaCode(
                admission_system_id=system.id,
                code=spec.code,
                canonical_label=spec.label,
                aliases=list(spec.aliases),
                description=spec.description,
                is_active=True,
                needs_verification=True,
                source_document_id=schedule.id,
                source_page=spec.source_page,
            )
        )
        session.flush()
        summary.quota_codes_created += 1


def _round_content_hash(*, year: int, round_code: str, source_document_id: uuid.UUID) -> str:
    return _sha256_text(
        _canonical_json(
            {
                "admission_system": SYSTEM_CODE,
                "examination_year": year,
                "round_code": round_code,
                "counselling_authority": AUTHORITY,
                "source_document_id": str(source_document_id),
            }
        )
    )


def _seed_rounds(
    session: Session,
    *,
    system: AdmissionSystem,
    documents: dict[str, SourceDocument],
    summary: SeedSummary,
) -> None:
    for year in ROUND_YEARS:
        document = documents[SCHEDULE_DOCUMENTS[year]]
        for round_code, round_name in ROUND_CODES:
            existing = (
                session.execute(
                    select(CounsellingRound)
                    .where(
                        CounsellingRound.admission_system_id == system.id,
                        CounsellingRound.examination_year == year,
                        CounsellingRound.round_code == round_code,
                    )
                    .order_by(CounsellingRound.created_at.desc(), CounsellingRound.id)
                )
                .scalars()
                .first()
            )
            if existing is not None:
                summary.counselling_rounds_reused += 1
                continue
            session.add(
                CounsellingRound(
                    admission_system_id=system.id,
                    examination_year=year,
                    round_code=round_code,
                    round_name=round_name,
                    counselling_authority=AUTHORITY,
                    # No dates: the schedule lists several distinct ranges per
                    # round (choice filling, allotment, confirmation, joining),
                    # so no single start/end is unambiguous.
                    starts_at=None,
                    ends_at=None,
                    source_document_id=document.id,
                    verification_status=VerificationStatus.PENDING_REVIEW,
                    is_synthetic=False,
                    content_hash=_round_content_hash(
                        year=year, round_code=round_code, source_document_id=document.id
                    ),
                )
            )
            session.flush()
            summary.counselling_rounds_created += 1


def seed_tnea_groundwork(
    session: Session,
    *,
    source_dir: Path,
    storage_dir: Path,
    now: datetime | None = None,
) -> SeedSummary:
    """Seed every TNEA groundwork row (caller commits); returns the summary."""
    missing = [spec.filename for spec in DOCUMENTS if not (source_dir / spec.filename).is_file()]
    if missing:
        raise SeedError(
            f"Missing official documents in {source_dir}: {', '.join(sorted(missing))}."
        )
    timestamp = now or datetime.now(UTC)
    summary = SeedSummary()
    system = _get_or_create_system(session, summary)
    _get_or_create_examination(session, system=system, summary=summary)
    data_source = _get_or_create_data_source(session, system=system, summary=summary)
    documents = _get_or_create_documents(
        session,
        data_source=data_source,
        source_dir=source_dir,
        storage_dir=storage_dir,
        now=timestamp,
        summary=summary,
    )
    _seed_rules(session, system=system, documents=documents, summary=summary)
    _seed_categories(session, system=system, brochure=documents[BROCHURE_2026], summary=summary)
    _seed_rounds(session, system=system, documents=documents, summary=summary)
    _seed_quotas(
        session,
        system=system,
        schedule=documents[SCHEDULE_DOCUMENTS[2026]],
        summary=summary,
    )
    return summary


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.db.seed_tnea_groundwork",
        description="Seed TNEA systems, sources, rules, categories, rounds and quotas.",
    )
    parser.add_argument(
        "--source-dir",
        default=None,
        help=(
            "Directory holding the six official TNEA PDFs. "
            "Defaults to the TNEA_DOCUMENTS_DIR environment variable."
        ),
    )
    parser.add_argument(
        "--storage-dir",
        default=None,
        help="Private document storage root. Defaults to LOCAL_STORAGE_DIR.",
    )
    return parser


def _resolve_source_dir(value: str | None) -> Path:
    raw = value or os.environ.get("TNEA_DOCUMENTS_DIR")
    if not raw:
        raise SeedError(
            "Pass --source-dir (or set TNEA_DOCUMENTS_DIR) to the directory with the "
            "official TNEA PDFs."
        )
    source_dir = Path(raw)
    if not source_dir.is_dir():
        raise SeedError(f"Source directory {source_dir} does not exist.")
    return source_dir


def main(argv: list[str] | None = None) -> int:
    """Run the seed against DATABASE_URL; returns the process exit code."""
    args = _build_parser().parse_args(argv)
    try:
        source_dir = _resolve_source_dir(args.source_dir)
        storage_dir = (
            Path(args.storage_dir) if args.storage_dir else get_settings().local_storage_dir
        )
        with get_session_factory()() as session:
            summary = seed_tnea_groundwork(session, source_dir=source_dir, storage_dir=storage_dir)
            session.commit()
    except SeedError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(summary.render())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
