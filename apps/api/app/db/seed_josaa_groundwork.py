"""Seed the JoSAA groundwork from the official JoSAA business rules.

Run it from ``apps/api`` (or pass a session to :func:`seed_josaa_groundwork`):

    python -m app.db.seed_josaa_groundwork --source-dir <dir with the PDF>

The source directory must hold the official PDF fetched from ``josaa.nic.in``::

    business_rules_2026.pdf    JoSAA 2026 Business Rules

``--source-file`` can point directly at the PDF instead (it overrides the
file name inside ``--source-dir``).

What it does:

* copies the PDF into private local storage under
  ``<LOCAL_STORAGE_DIR>/josaa/<year>/<sha256 prefix>/<file name>`` and records
  its SHA-256, so a changed document never overwrites the old file;
* create-or-reuses the JOSAA admission system, its JEE examination, the
  ``josaa.nic.in`` data source and the ``source_documents`` row for the PDF;
* inserts versioned ``eligibility_rules`` for 2026, always ``pending_review``
  with a source document and page (PDF page and printed page);
* inserts the ten JoSAA Program-Sections as ``category_codes`` and the
  ``AI``/``HS``/``OS`` seat quotas as ``quota_codes``, all
  ``needs_verification``.

CSAB is deliberately not created here: JoSAA's business rules defer CSAB
activities (special rounds, NEUT, supernumerary) to ``csab.nic.in``.

The script is idempotent: every row is looked up by its natural identity and
reused, so re-running it changes nothing. Rule content that differs from a
stored version is appended as a new version and the old one is marked
``superseded`` (history stays append-only).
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

SYSTEM_CODE = "JOSAA"
SYSTEM_NAME = "Joint Seat Allocation Authority"
OFFICIAL_URL = "https://josaa.nic.in"
SOURCE_DOMAIN = "josaa.nic.in"
SOURCE_NAME = "JoSAA Official Portal"
EXAMINATION_CODE = "JEE"
EXAMINATION_NAME = "JEE (Main and Advanced)"
EXAMINATION_CONDUCTING_BODY = "National Testing Agency / IIT (JEE Advanced)"
RULES_YEAR = 2026
RULES_FILENAME = "business_rules_2026.pdf"
RULES_URL = (
    "https://cdnbbsr.s3waas.gov.in/s313111c20aee51aeb480ecbd988cd8cc9/uploads/2026/06/"
    "20260601632081678.pdf"
)
RULES_TITLE = "JoSAA 2026 Business Rules"
DOCUMENT_MIME_TYPE = "application/pdf"
CONTENT_HASH_LENGTH = 16


class SeedError(Exception):
    """A user-facing seed failure (missing documents, conflicting stored content)."""


@dataclass(frozen=True)
class DocumentSpec:
    """One official PDF, where it came from and which admission year it covers."""

    year: int
    filename: str
    url: str
    title: str


DOCUMENTS: tuple[DocumentSpec, ...] = (
    DocumentSpec(
        year=RULES_YEAR,
        filename=RULES_FILENAME,
        url=RULES_URL,
        title=RULES_TITLE,
    ),
)


@dataclass(frozen=True)
class RuleSpec:
    """A versioned eligibility rule transcribed from the business rules."""

    rule_code: str
    description: str
    rule_value: dict[str, Any]
    source_page: str


# Every ``source_page`` names the PDF page and, where the PDF prints one, the
# printed page number (the PDF has front matter, so they differ by 8).
RULES: tuple[RuleSpec, ...] = (
    RuleSpec(
        rule_code="JEE_RANK_BASIS",
        description=(
            "Seat allocation in IITs and IISc is based on JEE (Advanced) 2026 rank; "
            "seat allocation in the NIT+ System is based on JEE (Main) 2026 rank."
        ),
        rule_value={
            "IIT": "JEE_ADVANCED_CRL",
            "IISc": "JEE_ADVANCED_CRL",
            "NIT": "JEE_MAIN_CRL",
            "IIEST": "JEE_MAIN_CRL",
            "IIIT": "JEE_MAIN_CRL",
            "GFTI": "JEE_MAIN_CRL",
        },
        source_page="PDF p.21 (printed p.13), Clause 16",
    ),
    RuleSpec(
        rule_code="JEE_CLASS_XII_ELIGIBILITY",
        description=(
            "Class XII (or equivalent) performance required for IITs/IISc "
            "(Annexure 2(a)) and the NIT+ System (Annexure 2(b)): 75% aggregate "
            "marks, or 65% for SC, ST and PwD candidates, or category-wise top 20 "
            "percentile."
        ),
        rule_value={
            "aggregate_percent": 75.0,
            "reserved_aggregate_percent": 65.0,
            "reserved_categories": ["SC", "ST", "PwD"],
            "alternative": "category-wise top 20 percentile",
        },
        source_page="PDF pp.88, 93 (printed pp.80, 85)",
    ),
    RuleSpec(
        rule_code="JEE_TIE_BREAK",
        description=(
            "JoSAA applies no tie-breaking: the rank lists supplied by the JEE Apex "
            "Board are used as such even when candidates share a rank."
        ),
        rule_value={
            "rule": "none",
            "detail": (
                "JoSAA does not apply tie-breaking norms; JEE rank lists are used as provided"
            ),
        },
        source_page="PDF p.23 (printed p.15), Clause 19",
    ),
    RuleSpec(
        rule_code="JEE_SEAT_CATEGORY_RANK_LIST",
        description=(
            "Rank list used for each seat category (Section VI rank lists, "
            "Section VII allocation sequence). PwD seat categories are considered "
            "through the PwD rank lists."
        ),
        rule_value={
            "OPEN": "CRL",
            "GEN-EWS": "GEN-EWS rank list",
            "OBC-NCL": "OBC-NCL rank list",
            "SC": "SC rank list",
            "ST": "ST rank list",
            "note": "PwD variants exist but require a PwD flag the student form does not collect",
        },
        source_page="PDF pp.21, 24-30 (printed pp.13, 16-21)",
    ),
)


@dataclass(frozen=True)
class CategorySpec:
    """A JoSAA Program-Section (seat category) with its eligible category tags."""

    code: str
    eligible_tags: tuple[str, ...]


# The ten Program-Sections exactly as printed in Clause 9; OPEN is the open
# seat category. Clause 10 maps each one to the candidate category tags that
# may compete for it.
CATEGORIES: tuple[CategorySpec, ...] = (
    CategorySpec(
        "OPEN",
        (
            "GEN",
            "GEN-EWS",
            "OBC-NCL",
            "SC",
            "ST",
            "GEN-PwD",
            "GEN-EWS-PwD",
            "OBC-NCL-PwD",
            "SC-PwD",
            "ST-PwD",
        ),
    ),
    CategorySpec("GEN-EWS", ("GEN-EWS", "GEN-EWS-PwD")),
    CategorySpec("OBC-NCL", ("OBC-NCL", "OBC-NCL-PwD")),
    CategorySpec("SC", ("SC", "SC-PwD")),
    CategorySpec("ST", ("ST", "ST-PwD")),
    CategorySpec(
        "OPEN-PwD",
        ("GEN-PwD", "GEN-EWS-PwD", "OBC-NCL-PwD", "SC-PwD", "ST-PwD"),
    ),
    CategorySpec("GEN-EWS-PwD", ("GEN-EWS-PwD",)),
    CategorySpec("OBC-NCL-PwD", ("OBC-NCL-PwD",)),
    CategorySpec("SC-PwD", ("SC-PwD",)),
    CategorySpec("ST-PwD", ("ST-PwD",)),
)
CATEGORY_SOURCE_PAGE = "PDF pp.17-18 (printed pp.9-10), Clauses 9-10"


@dataclass(frozen=True)
class QuotaSpec:
    """One JoSAA seat quota, with its official definition."""

    code: str
    label: str
    aliases: tuple[str, ...]
    description: str
    source_page: str


QUOTAS: tuple[QuotaSpec, ...] = (
    QuotaSpec(
        code="AI",
        label="All India quota",
        aliases=("AI", "All India"),
        description=(
            'All India quota: "In all the Institutes not mentioned above, there is '
            'only one seat quota i.e. All India quota." (Clause 11(iv)). Assam '
            "University, Silchar, BIT and Puducherry Technological University "
            "distribute seats into Home State quota and All India quota "
            "(Clause 11(iii))."
        ),
        source_page="PDF p.19 (printed p.11), Clause 11(iii)-(iv)",
    ),
    QuotaSpec(
        code="HS",
        label="Home State quota",
        aliases=("HS", "Home State"),
        description=(
            'Home State quota: "ONLY for candidates whose Home State/UT, as '
            "determined by the State Code of Eligibility, is the same as the "
            'state/UT in which the institute is located." (Clause 11(i)). NIT Goa '
            "and NIT Srinagar further distribute 50% Home State seats (Clause 12)."
        ),
        source_page="PDF pp.18-19 (printed pp.10-11), Clauses 11(i), 12",
    ),
    QuotaSpec(
        code="OS",
        label="Other States Quota",
        aliases=("OS", "Other State", "Other States"),
        description=(
            'Other States Quota: "includes all the States and Union Territories '
            'EXCEPT the Home State [or Home Union Territory]." (Clause 11(i)).'
        ),
        source_page="PDF p.18 (printed p.10), Clause 11(i)",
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
        )
        lines = ["JoSAA groundwork seed complete"]
        for label, created, reused in rows:
            lines.append(f"  {label:<22} created={created} reused={reused}")
        if self.eligibility_rules_superseded:
            lines.append(f"  superseded rule versions: {self.eligibility_rules_superseded}")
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
    return f"josaa/{spec.year}/{content_hash[:CONTENT_HASH_LENGTH]}/{spec.filename}"


def _archive_document(spec: DocumentSpec, *, source: Path, storage_dir: Path) -> tuple[str, int]:
    """Copy one PDF into private storage (once) and return (sha256, size)."""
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
    source_file: Path | None,
    storage_dir: Path,
    now: datetime,
    summary: SeedSummary,
) -> dict[str, SourceDocument]:
    """Archive and register every PDF; returns rows keyed by file name."""
    documents: dict[str, SourceDocument] = {}
    for spec in DOCUMENTS:
        source = source_file if source_file is not None else source_dir / spec.filename
        content_hash, file_size = _archive_document(spec, source=source, storage_dir=storage_dir)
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
    document: SourceDocument,
    summary: SeedSummary,
) -> None:
    for spec in RULES:
        content_hash = _rule_content_hash(spec, year=RULES_YEAR, source_document_id=document.id)
        existing = (
            session.execute(
                select(EligibilityRule)
                .where(
                    EligibilityRule.admission_system_id == system.id,
                    EligibilityRule.examination_year == RULES_YEAR,
                    EligibilityRule.rule_code == spec.rule_code,
                )
                .order_by(EligibilityRule.created_at.desc(), EligibilityRule.id)
            )
            .scalars()
            .all()
        )
        current = [
            rule for rule in existing if rule.verification_status != VerificationStatus.SUPERSEDED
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
                examination_year=RULES_YEAR,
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
                    "examination_year": RULES_YEAR,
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
                # The business rules print the Program-Section name as the label.
                canonical_label=spec.code,
                # Section VII prints each seat category with its quota suffix.
                aliases=[spec.code, f"{spec.code} (AI)", f"{spec.code} (HS)", f"{spec.code} (OS)"],
                description=(
                    "Program-Section (seat category) of the JoSAA 2026 Business Rules. "
                    f"Eligible category tags: {', '.join(spec.eligible_tags)} (Clause 10)."
                ),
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
    """Create-or-reuse the JoSAA seat quotas; never overwrite a row."""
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


def seed_josaa_groundwork(
    session: Session,
    *,
    source_dir: Path,
    storage_dir: Path,
    source_file: Path | None = None,
    now: datetime | None = None,
) -> SeedSummary:
    """Seed every JoSAA groundwork row (caller commits); returns the summary."""
    if source_file is not None:
        if not source_file.is_file():
            raise SeedError(f"Source document {source_file} does not exist.")
    else:
        missing = [
            spec.filename for spec in DOCUMENTS if not (source_dir / spec.filename).is_file()
        ]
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
        source_file=source_file,
        storage_dir=storage_dir,
        now=timestamp,
        summary=summary,
    )
    document = documents[RULES_FILENAME]
    _seed_rules(session, system=system, document=document, summary=summary)
    _seed_categories(session, system=system, document=document, summary=summary)
    _seed_quotas(session, system=system, document=document, summary=summary)
    return summary


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.db.seed_josaa_groundwork",
        description="Seed the JoSAA system, source, document, rules, categories and quotas.",
    )
    parser.add_argument(
        "--source-dir",
        default=None,
        help=(
            "Directory holding the official JoSAA business-rules PDF. "
            "Defaults to the JOSAA_DOCUMENTS_DIR environment variable."
        ),
    )
    parser.add_argument(
        "--source-file",
        default=None,
        help="Path to the business-rules PDF; overrides --source-dir.",
    )
    parser.add_argument(
        "--storage-dir",
        default=None,
        help="Private document storage root. Defaults to LOCAL_STORAGE_DIR.",
    )
    return parser


def _resolve_source(value_dir: str | None, value_file: str | None) -> tuple[Path, Path | None]:
    if value_file:
        source_file = Path(value_file)
        if not source_file.is_file():
            raise SeedError(f"Source document {source_file} does not exist.")
        return source_file.parent, source_file
    raw = value_dir or os.environ.get("JOSAA_DOCUMENTS_DIR")
    if not raw:
        raise SeedError(
            "Pass --source-dir or --source-file (or set JOSAA_DOCUMENTS_DIR) to the "
            "directory with the official JoSAA PDF."
        )
    source_dir = Path(raw)
    if not source_dir.is_dir():
        raise SeedError(f"Source directory {source_dir} does not exist.")
    return source_dir, None


def main(argv: list[str] | None = None) -> int:
    """Run the seed against DATABASE_URL; returns the process exit code."""
    args = _build_parser().parse_args(argv)
    try:
        source_dir, source_file = _resolve_source(args.source_dir, args.source_file)
        storage_dir = (
            Path(args.storage_dir) if args.storage_dir else get_settings().local_storage_dir
        )
        with get_session_factory()() as session:
            summary = seed_josaa_groundwork(
                session,
                source_dir=source_dir,
                storage_dir=storage_dir,
                source_file=source_file,
            )
            session.commit()
    except SeedError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(summary.render())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
