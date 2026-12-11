"""Seed the NEET groundwork: MCC structure only and Tamil Nadu medical rules.

Run it from ``apps/api`` (or pass a session to :func:`seed_neet_groundwork`)::

    python -m app.db.seed_neet_groundwork --source-dir <dir with the two PDFs>

The source directory must hold the official Tamil Nadu MBBS/BDS prospectuses::

    mbbs_prospectus_2024.pdf    TN MBBS/BDS Prospectus 2024-2025
    mbbs_prospectus_2025.pdf    TN MBBS/BDS Prospectus 2025-2026

What it does:

* creates the two counselling systems as separate ``admission_systems`` rows,
  ``MCC`` (Medical Counselling Committee) and ``TN_MEDICAL`` (Tamil Nadu
  Selection Committee, DME), each with its own ``NEET`` examination row;
* leaves MCC with structure only: no data source, documents, categories,
  quotas, rounds or records. The summary always states
  ``MCC: structure only - data not available``;
* copies the two prospectuses into private local storage under
  ``<LOCAL_STORAGE_DIR>/neet/tn/<session year>/<sha256 prefix>/<file name>``
  and records their SHA-256 and size;
* inserts versioned ``eligibility_rules`` for 2024 and 2025, always
  ``pending_review`` with a source document and page (PDF page and printed
  page): NEET qualifying percentiles, Tamil Nadu nativity, communal
  reservation, PwD 5%, the 7.5% Government School quota and its no-exit
  condition, Ex-servicemen and Sports seat counts, the Government/Management/
  NRI quota definitions, the age limit and the service bond;
* inserts the seven Tamil Nadu communal ``category_codes`` and the seven seat
  ``quota_codes`` (GQ, MQ, NRI, PWD, SPORTS, EXSERVICEMEN, GOVT_SCHOOL_7_5),
  all with ``needs_verification`` true and a source document and page;
* inserts ``counselling_rounds`` (Round 1, Round 2, Round 3, Stray) for 2024
  and 2025 only, ``pending_review`` with NULL dates. 2026 rounds are not
  seeded because the schedule is not available.

Only manually extracted rule text is stored. No admission records are
created and no allotment list is imported: candidate names and application
numbers never enter the database.

The script is idempotent: every row is looked up by its natural identity and
reused. Rule content that differs from a stored version is appended as a new
version and the old one is marked ``superseded`` (history stays append-only).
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

MCC_CODE = "MCC"
MCC_NAME = "Medical Counselling Committee"
MCC_URL = "https://mcc.nic.in"

TN_SYSTEM_CODE = "TN_MEDICAL"
TN_SYSTEM_NAME = "Selection Committee, Directorate of Medical Education and Research, Tamil Nadu"
TN_URL = "https://tnmedicalselection.net"
SOURCE_DOMAIN = "tnmedicalselection.net"
SOURCE_NAME = "Tamil Nadu Selection Committee (DME)"

EXAMINATION_CODE = "NEET"
EXAMINATION_NAME = "NEET (UG)"
EXAMINATION_CONDUCTING_BODY = "National Testing Agency"

TN_AUTHORITY = "Selection Committee, DME, Tamil Nadu"
DOCUMENT_MIME_TYPE = "application/pdf"
CONTENT_HASH_LENGTH = 16
ROUND_CODES: tuple[tuple[str, str], ...] = (
    ("ROUND_1", "Round 1"),
    ("ROUND_2", "Round 2"),
    ("ROUND_3", "Round 3"),
    ("STRAY", "Stray Round"),
)
ROUND_YEARS = (2024, 2025)


class SeedError(Exception):
    """A user-facing seed failure (missing documents, conflicting stored content)."""


@dataclass(frozen=True)
class DocumentSpec:
    """One official PDF, where it came from and which admission session it covers."""

    year: int
    session_label: str
    filename: str
    url: str
    title: str


DOCUMENTS: tuple[DocumentSpec, ...] = (
    DocumentSpec(
        year=2024,
        session_label="2024-2025",
        filename="mbbs_prospectus_2024.pdf",
        url="https://tnmedicalselection.net/archives/23042025002149173.pdf",
        title="TN MBBS/BDS Prospectus 2024-2025",
    ),
    DocumentSpec(
        year=2025,
        session_label="2025-2026",
        filename="mbbs_prospectus_2025.pdf",
        url="https://tnmedicalselection.net/archives/21052026022251051.pdf",
        title="TN MBBS/BDS Prospectus 2025-2026",
    ),
)

# The 2025 prospectus is the source for the one-off lookup rows (categories
# and quotas), as the latest official version.
LATEST_DOCUMENT_YEAR = 2025


@dataclass(frozen=True)
class RuleSpec:
    """A versioned eligibility rule transcribed from a prospectus.

    ``source_pages`` maps an examination year to the page citation. A rule
    stated in only one year's prospectus simply lists that year.
    """

    rule_code: str
    description: str
    rule_value: dict[str, Any]
    source_pages: dict[int, str]


RULES: tuple[RuleSpec, ...] = (
    RuleSpec(
        rule_code="NEET_QUALIFYING_PERCENTILE",
        description=(
            "Minimum NEET UG percentile for admission to MBBS/BDS: 50th for the "
            "unreserved category, 40th for SC, ST and OBC, 45th for PwD unreserved "
            "and 40th for PwD SC/ST/OBC candidates."
        ),
        rule_value={
            "unreserved": 50,
            "sc_st_obc": 40,
            "pwd_unreserved": 45,
            "pwd_sc_st_obc": 40,
            "unit": "percentile",
            "lowering": ("the Government of India may lower the minimum marks for a given year"),
        },
        source_pages={
            2024: "PDF pp.22-23 (printed pp.22-23), Clause 10(a)",
            2025: "PDF p.23 (printed p.23), Clause 10(a)",
        },
    ),
    RuleSpec(
        rule_code="TN_NATIVITY_REQUIREMENT",
        description=(
            "Candidate should be native of Tamil Nadu and submit a Nativity Certificate "
            "issued by the competent authority of the Government of Tamil Nadu. A "
            "Permanent Residence Certificate is not accepted in lieu, and other-State "
            "candidates residing in Tamil Nadu cannot claim Tamil Nadu nativity."
        ),
        rule_value={
            "native_state": "Tamil Nadu",
            "nativity_certificate_required": True,
            "nativity_certificate_authority": ("competent authority of Government of Tamil Nadu"),
            "permanent_residence_certificate_accepted": False,
            "other_state_residents_residing_in_tn": ("cannot claim Tamil Nadu nativity"),
            "subject_to_pending_writ_petitions": True,
        },
        source_pages={
            2024: "PDF pp.20-21 (printed pp.20-21), Clause 8",
            2025: "PDF pp.21-22 (printed pp.21-22), Clause 8",
        },
    ),
    RuleSpec(
        rule_code="TN_COMMUNAL_RESERVATION",
        description=(
            "Rule of reservation for Government seats in Tamil Nadu MBBS/BDS "
            "counselling: OC 31%, BC 30% (3.5% within for Muslims), MBC 20%, "
            "SC 18% (16% of the SC quota is allocated to Arunthathiyars under Tamil "
            "Nadu Act No.4 of 2009 - a share of SC seats, not 16% of all seats), ST 1%."
        ),
        rule_value={
            "OC": 31,
            "BC": 30,
            "BC_muslim_within_BC": 3.5,
            "MBC": 20,
            "SC": 18,
            "SC_arunthathiyar_share_of_SC": 16,
            "ST": 1,
            "unit": (
                "percent of Government seats; SC_arunthathiyar_share_of_SC is a share "
                "of the SC quota (about 3% of all seats), not of all seats"
            ),
        },
        source_pages={
            2024: "PDF p.48 (printed p.48), Clause 18(i)",
            2025: "PDF p.48 (printed p.48), Clause 18(i)",
        },
    ),
    RuleSpec(
        rule_code="PWD_RESERVATION",
        description=(
            "5% of seats are reserved for Persons with Benchmark Disabilities under the "
            "Rights of Persons with Disabilities Act, 2016; candidates with less than "
            "40% disability are not eligible for the PwD reservation."
        ),
        rule_value={
            "seats_percent": 5,
            "minimum_disability_percent": 40,
            "act": "Rights of Persons with Disabilities Act, 2016",
            "certificate": (
                "Regional Medical Board, Rajiv Gandhi Government General Hospital, Chennai"
            ),
            "scope_in_clause": "Government Medical / Dental Institutions",
            "scope_in_glossary": "all institutions",
            "unfilled_seats": "added to General Category in Round 1",
        },
        source_pages={
            2024: "PDF p.31 (printed p.31), Clause 14.4(a)",
            2025: "PDF p.32 (printed p.32), Clause 14.4(a)",
        },
    ),
    RuleSpec(
        rule_code="GOVT_SCHOOL_7_5_RESERVATION",
        description=(
            "7.5% of Government seats are set apart on preferential basis for students "
            "who studied VI to XII in Government schools, under Tamil Nadu Act No.34 of "
            "2020. Students who availed the reservation are not allowed to exit UG "
            "medical seats."
        ),
        rule_value={
            "percent_of_government_seats": 7.5,
            "act": (
                "Tamil Nadu Admission to Undergraduate Courses in Medicine, Dentistry, "
                "Indian Medicine and Homoeopathy on preferential basis to students of "
                "Government Schools Act, 2020"
            ),
            "act_number": "Tamil Nadu Act No.34 of 2020",
            "exit_allowed": False,
            "no_exit_consequence": (
                "pay the Discontinuation Fee (clause 23) and the amount the Government "
                "incurred on educational expenses"
            ),
        },
        source_pages={
            2024: "PDF pp.47-49 (printed pp.47-49), Clause 18",
            2025: "PDF pp.47-49 (printed pp.47-49), Clause 18",
        },
    ),
    RuleSpec(
        rule_code="EXSERVICEMEN_SEATS",
        description=(
            "Seats reserved for Children of Ex-Servicemen in Government Medical/Dental "
            "Colleges: MBBS 10, BDS 1."
        ),
        rule_value={
            "mbbs_seats": 10,
            "bds_seats": 1,
            "institution_scope": "Government Medical / Dental Colleges",
        },
        source_pages={
            2024: "PDF p.29 (printed p.29), Clause 14.2",
            2025: "PDF p.30 (printed p.30), Clause 14.2",
        },
    ),
    RuleSpec(
        rule_code="SPORTS_SEATS",
        description=(
            "Seats reserved for Eminent Sports Persons in Government Medical/Dental "
            "Colleges: MBBS 7, BDS 1."
        ),
        rule_value={
            "mbbs_seats": 7,
            "bds_seats": 1,
            "institution_scope": "Government Medical / Dental Colleges",
        },
        source_pages={
            2024: "PDF p.30 (printed p.30), Clause 14.3",
            2025: "PDF p.31 (printed p.31), Clause 14.3",
        },
    ),
    RuleSpec(
        rule_code="GOVT_QUOTA_DEFINITION",
        description=(
            "Government Quota (GQ): seats allotted by the Tamil Nadu Medical Selection "
            "Committee under Government Quota."
        ),
        rule_value={
            "code": "GQ",
            "definition": (
                "seats allotted by the Tamil Nadu Medical Selection Committee under "
                "Government Quota"
            ),
            "includes": (
                "all Government Medical / Dental College seats and a proportion "
                "(50% or more) of seats in Self-Financing Medical / Dental Colleges"
            ),
        },
        source_pages={
            2024: "PDF p.7 (printed p.7), Glossary 10",
            2025: "PDF p.8 (printed p.8), Glossary 10",
        },
    ),
    RuleSpec(
        rule_code="MANAGEMENT_QUOTA_DEFINITION",
        description=(
            "Management Quota (MQ): proportion of Self-Financing Medical/Dental College "
            "seats under Management Quota (35% or less), with a higher fee than GQ."
        ),
        rule_value={
            "code": "MQ",
            "definition": (
                "seats in Self-Financing Medical / Dental Colleges under Management Quota"
            ),
            "share_of_sf_college_seats": "35% or less",
            "fee_note": "higher fee structure compared to GQ seats",
        },
        source_pages={
            2024: "PDF p.7 (printed p.7), Glossary 11",
            2025: "PDF p.8 (printed p.8), Glossary 11",
        },
    ),
    RuleSpec(
        rule_code="NRI_QUOTA_DEFINITION",
        description=(
            "NRI Quota: proportion of Self-Financing Medical/Dental College seats "
            "reserved for NRI candidates (15% of Self-Financing college seats)."
        ),
        rule_value={
            "code": "NRI",
            "definition": (
                "seats in Self-Financing Medical / Dental Colleges reserved for NRI candidates"
            ),
            "share_of_sf_college_seats": "15%",
        },
        source_pages={
            2024: "PDF p.7 (printed p.7), Glossary 12",
            2025: "PDF p.8 (printed p.8), Glossary 12",
        },
    ),
    RuleSpec(
        rule_code="AGE_LIMIT",
        description=(
            "Candidate should have completed 17 years of age at the time of admission, "
            "or complete 17 years on or before 31 December of the admission year."
        ),
        rule_value={
            "minimum_age_years": 17,
            "deadline": "on or before 31 December of the admission year",
            "basis": "NEET UG bulletin",
        },
        source_pages={
            2024: "PDF p.20 (printed p.20), Clause 6",
            2025: "PDF p.20 (printed p.20), Clause 6",
        },
    ),
    RuleSpec(
        rule_code="SERVICE_BOND",
        description=(
            "Bond signed at admission: on Government demand within two years of "
            "registering as a Medical Practitioner, serve at least five years in the "
            "specified rural areas; breach attracts Rs 5,00,000 and discontinuation "
            "Rs 10,00,000."
        ),
        rule_value={
            "rural_service_years": 5,
            "service_trigger": (
                "on demand by the Government within two years of registering as a "
                "Medical Practitioner"
            ),
            "breach_penalty_inr": 500000,
            "discontinuation_penalty_inr": 1000000,
        },
        source_pages={
            2024: "PDF pp.92-93 Annex-IX; p.188 Annex-III",
            2025: "PDF p.91 Annex-IX; pp.186-187 (p.55-56) Annex-III",
        },
    ),
)


@dataclass(frozen=True)
class CategorySpec:
    """A Tamil Nadu communal category code with its official reservation."""

    code: str
    label: str
    aliases: tuple[str, ...]
    description: str


CATEGORIES: tuple[CategorySpec, ...] = (
    CategorySpec(
        "OC",
        "Open Competition",
        ("OC", "Open Competition"),
        "Open Competition. Reservation 31% of Government seats "
        "(TN MBBS/BDS Prospectus 2025-2026, p.48).",
    ),
    CategorySpec(
        "BC",
        "Backward Class",
        ("BC", "Backward Class"),
        "Backward Class. Reservation 30%; within it 3.5% is provided for Muslims "
        "(TN MBBS/BDS Prospectus 2025-2026, p.48).",
    ),
    CategorySpec(
        "BCM",
        "Backward Class (Muslim)",
        ("BCM", "BC (Muslim)", "Backward Class (Muslim)"),
        "Backward Class (Muslim). No separate percentage is printed; the 3.5% within "
        "the 30% Backward Class reservation is provided for Muslims (p.48).",
    ),
    CategorySpec(
        "MBC_DNC",
        "Most Backward Class / Denotified Communities",
        ("MBC", "DNC", "MBC & DNC", "MBC/DNC"),
        "Most Backward Class / Denotified Communities. Most Backward Class reservation "
        "20% (p.48); the community certificate table groups MBC and DNC together (p.22).",
    ),
    CategorySpec(
        "SC",
        "Scheduled Caste",
        ("SC", "Scheduled Caste"),
        "Scheduled Caste. Reservation 18% (TN MBBS/BDS Prospectus 2025-2026, p.48).",
    ),
    CategorySpec(
        "SCA",
        "Scheduled Caste (Arunthathiyar)",
        ("SCA", "Scheduled Caste (Arunthathiyar)", "Arunthathiyar"),
        "Scheduled Caste (Arunthathiyar). 16% of the 18% Scheduled Caste quota is "
        "allocated to Arunthathiyars under Tamil Nadu Act No.4 of 2009 (p.48).",
    ),
    CategorySpec(
        "ST",
        "Scheduled Tribes",
        ("ST", "Scheduled Tribes"),
        "Scheduled Tribes. Reservation 1% (TN MBBS/BDS Prospectus 2025-2026, p.48).",
    ),
)
CATEGORY_SOURCE_PAGE = "PDF p.48 (printed p.48), Clause 18(i)"


@dataclass(frozen=True)
class QuotaSpec:
    """One Tamil Nadu seat quota, with its official definition."""

    code: str
    label: str
    aliases: tuple[str, ...]
    description: str
    source_page: str


QUOTAS: tuple[QuotaSpec, ...] = (
    QuotaSpec(
        code="GQ",
        label="Government Quota",
        aliases=("GQ", "Government Quota"),
        description=(
            "Government Quota: seats allotted by the Tamil Nadu Medical Selection "
            "Committee under Government Quota, including all Government Medical / "
            "Dental College seats and a proportion (50% or more) of seats in "
            "Self-Financing Medical / Dental Colleges."
        ),
        source_page="PDF p.8 (printed p.8), Glossary 10",
    ),
    QuotaSpec(
        code="MQ",
        label="Management Quota",
        aliases=("MQ", "Management Quota"),
        description=(
            "Management Quota: seats in Self-Financing Medical / Dental Colleges under "
            "Management Quota (35% or less), with a higher fee than GQ seats."
        ),
        source_page="PDF p.8 (printed p.8), Glossary 11",
    ),
    QuotaSpec(
        code="NRI",
        label="NRI Quota",
        aliases=("NRI", "NRI Quota"),
        description=(
            "NRI Quota: seats in Self-Financing Medical / Dental Colleges reserved for "
            "NRI candidates (15% of Self-Financing college seats)."
        ),
        source_page="PDF p.8 (printed p.8), Glossary 12",
    ),
    QuotaSpec(
        code="PWD",
        label="PwD Quota",
        aliases=("PwD", "Persons with Benchmark Disabilities", "Persons with Disabilities"),
        description=(
            "PwD Quota: seats reserved for Persons with Disability (5% of seats), "
            "certified by the Regional Medical Board, RGGGH, Chennai."
        ),
        source_page="PDF p.9 (printed p.9), Glossary 13",
    ),
    QuotaSpec(
        code="EXSERVICEMEN",
        label="Ex-Servicemen Quota",
        aliases=("Ex-Servicemen", "Children of Ex-Servicemen"),
        description=(
            "Ex-Servicemen Quota: seats reserved for Children of Ex-Servicemen in "
            "Government Medical / Dental Colleges (MBBS 10, BDS 1) as explained in "
            "Clause 14.2."
        ),
        source_page="PDF p.9 (printed p.9), Glossary 14",
    ),
    QuotaSpec(
        code="SPORTS",
        label="Sports Quota",
        aliases=("Sports", "Eminent Sports Person"),
        description=(
            "Sports Quota: seats reserved for Eminent Sports Persons in Government "
            "Medical / Dental Colleges (MBBS 7, BDS 1) as explained in Clause 14.3."
        ),
        source_page="PDF p.9 (printed p.9), Glossary 15",
    ),
    QuotaSpec(
        code="GOVT_SCHOOL_7_5",
        label="7.5% Special Preferential Quota",
        aliases=("7.5%", "Government School 7.5%", "Govt. School 7.5% Category"),
        description=(
            "7.5% of Government seats in Government Colleges and Government seats in "
            "Self-Financing Colleges, reserved on preferential basis for students who "
            "studied VI to XII in State Government schools and qualified NEET-UG "
            "(Tamil Nadu Act No.34 of 2020)."
        ),
        source_page="PDF pp.9, 47-49 (printed pp.9, 47-49)",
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
    quota_codes_created: int = 0
    quota_codes_reused: int = 0
    counselling_rounds_created: int = 0
    counselling_rounds_reused: int = 0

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
            ("quota_codes", self.quota_codes_created, self.quota_codes_reused),
            ("counselling_rounds", self.counselling_rounds_created, self.counselling_rounds_reused),
        )
        lines = ["NEET groundwork seed complete"]
        for label, created, reused in rows:
            lines.append(f"  {label:<22} created={created} reused={reused}")
        if self.eligibility_rules_superseded:
            lines.append(f"  superseded rule versions: {self.eligibility_rules_superseded}")
        lines.append("MCC: structure only - data not available")
        lines.append(
            "  category_codes/quota_codes: seeded needs_verification, awaiting owner confirmation."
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
    return f"neet/tn/{spec.session_label}/{content_hash[:CONTENT_HASH_LENGTH]}/{spec.filename}"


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


def _get_or_create_system(
    session: Session, *, code: str, name: str, official_url: str, summary: SeedSummary
) -> AdmissionSystem:
    system = session.execute(
        select(AdmissionSystem).where(AdmissionSystem.code == code)
    ).scalar_one_or_none()
    if system is not None:
        summary.admission_systems_reused += 1
        return system
    system = AdmissionSystem(code=code, name=name, official_url=official_url)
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
            Examination.code == EXAMINATION_CODE,
        )
    ).scalar_one_or_none()
    if examination is not None:
        summary.examinations_reused += 1
        return examination
    examination = Examination(
        admission_system_id=system.id,
        code=EXAMINATION_CODE,
        name=EXAMINATION_NAME,
        conducting_body=EXAMINATION_CONDUCTING_BODY,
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
        base_url=TN_URL,
        admission_system_id=system.id,
        source_type=SourceType.OFFICIAL_AUTHORITY,
        reliability_tier=1,
        crawl_policy=CrawlPolicy.MANUAL_ONLY,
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
) -> dict[int, SourceDocument]:
    """Archive and register every PDF; returns rows keyed by examination year."""
    documents: dict[int, SourceDocument] = {}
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
        documents[spec.year] = document
    return documents


def _rule_content_hash(spec: RuleSpec, *, year: int, source_document_id: uuid.UUID) -> str:
    return _sha256_text(
        _canonical_json(
            {
                "admission_system": TN_SYSTEM_CODE,
                "examination_year": year,
                "rule_code": spec.rule_code,
                "rule_value": spec.rule_value,
                "source_document_id": str(source_document_id),
                "source_page": spec.source_pages[year],
            }
        )
    )


def _seed_rules(
    session: Session,
    *,
    system: AdmissionSystem,
    documents: dict[int, SourceDocument],
    summary: SeedSummary,
) -> None:
    for year in sorted(documents):
        document = documents[year]
        for spec in RULES:
            source_page = spec.source_pages.get(year)
            if source_page is None:
                continue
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
                    source_page=source_page,
                    extraction_method=ExtractionMethod.MANUAL,
                    verification_status=VerificationStatus.PENDING_REVIEW,
                    supersedes_id=latest.id if latest is not None else None,
                    is_synthetic=False,
                    content_hash=content_hash,
                    raw_row={
                        "source_url": document.url,
                        "source_page": source_page,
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
    document: SourceDocument,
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
                description=spec.description,
                needs_verification=True,
                source_document_id=document.id,
                source_page=CATEGORY_SOURCE_PAGE,
            )
        )
        session.flush()
        summary.category_codes_created += 1


def _seed_quotas(
    session: Session,
    *,
    system: AdmissionSystem,
    document: SourceDocument,
    summary: SeedSummary,
) -> None:
    """Create-or-reuse the Tamil Nadu seat quotas; never overwrite a row."""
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
                source_document_id=document.id,
                source_page=spec.source_page,
            )
        )
        session.flush()
        summary.quota_codes_created += 1


def _round_content_hash(*, year: int, round_code: str, source_document_id: uuid.UUID) -> str:
    return _sha256_text(
        _canonical_json(
            {
                "admission_system": TN_SYSTEM_CODE,
                "examination_year": year,
                "round_code": round_code,
                "counselling_authority": TN_AUTHORITY,
                "source_document_id": str(source_document_id),
            }
        )
    )


def _seed_rounds(
    session: Session,
    *,
    system: AdmissionSystem,
    documents: dict[int, SourceDocument],
    summary: SeedSummary,
) -> None:
    for year in ROUND_YEARS:
        document = documents[year]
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
                    counselling_authority=TN_AUTHORITY,
                    # No dates: the counselling schedule is published separately
                    # and is not available in the prospectus.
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


def seed_neet_groundwork(
    session: Session,
    *,
    source_dir: Path,
    storage_dir: Path,
    now: datetime | None = None,
) -> SeedSummary:
    """Seed every NEET groundwork row (caller commits); returns the summary."""
    missing = [spec.filename for spec in DOCUMENTS if not (source_dir / spec.filename).is_file()]
    if missing:
        raise SeedError(
            f"Missing official documents in {source_dir}: {', '.join(sorted(missing))}."
        )
    timestamp = now or datetime.now(UTC)
    summary = SeedSummary()
    # MCC has structure only until official files are supplied by the owner.
    mcc = _get_or_create_system(
        session, code=MCC_CODE, name=MCC_NAME, official_url=MCC_URL, summary=summary
    )
    _get_or_create_examination(session, system=mcc, summary=summary)
    tn = _get_or_create_system(
        session,
        code=TN_SYSTEM_CODE,
        name=TN_SYSTEM_NAME,
        official_url=TN_URL,
        summary=summary,
    )
    _get_or_create_examination(session, system=tn, summary=summary)
    data_source = _get_or_create_data_source(session, system=tn, summary=summary)
    documents = _get_or_create_documents(
        session,
        data_source=data_source,
        source_dir=source_dir,
        storage_dir=storage_dir,
        now=timestamp,
        summary=summary,
    )
    _seed_rules(session, system=tn, documents=documents, summary=summary)
    _seed_categories(
        session,
        system=tn,
        document=documents[LATEST_DOCUMENT_YEAR],
        summary=summary,
    )
    _seed_quotas(
        session,
        system=tn,
        document=documents[LATEST_DOCUMENT_YEAR],
        summary=summary,
    )
    _seed_rounds(session, system=tn, documents=documents, summary=summary)
    return summary


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.db.seed_neet_groundwork",
        description=(
            "Seed MCC structure and the Tamil Nadu medical source, rules, "
            "categories, quotas and rounds."
        ),
    )
    parser.add_argument(
        "--source-dir",
        default=None,
        help=(
            "Directory holding the two official Tamil Nadu prospectus PDFs. "
            "Defaults to the NEET_DOCUMENTS_DIR environment variable."
        ),
    )
    parser.add_argument(
        "--storage-dir",
        default=None,
        help="Private document storage root. Defaults to LOCAL_STORAGE_DIR.",
    )
    return parser


def _resolve_source_dir(value: str | None) -> Path:
    raw = value or os.environ.get("NEET_DOCUMENTS_DIR")
    if not raw:
        raise SeedError(
            "Pass --source-dir (or set NEET_DOCUMENTS_DIR) to the directory with the "
            "official Tamil Nadu prospectus PDFs."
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
            summary = seed_neet_groundwork(session, source_dir=source_dir, storage_dir=storage_dir)
            session.commit()
    except SeedError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(summary.render())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
