"""The JoSAA groundwork seed: complete rows, provenance and idempotency.

These tests need the official JoSAA business-rules PDF. It comes from
``JOSAA_DOCUMENTS_DIR`` when set, otherwise from
``<system temp dir>/opencode/josaa``. Without the PDF (for example in CI) the
tests skip instead of failing.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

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
from app.db.seed_josaa_groundwork import (
    DOCUMENTS,
    RULES_FILENAME,
    seed_josaa_groundwork,
)

EXPECTED_CATEGORY_CODES = {
    "OPEN",
    "OPEN-PwD",
    "GEN-EWS",
    "GEN-EWS-PwD",
    "OBC-NCL",
    "OBC-NCL-PwD",
    "SC",
    "SC-PwD",
    "ST",
    "ST-PwD",
}
EXPECTED_QUOTA_CODES = {"AI", "HS", "OS"}
EXPECTED_RULE_CODES = {
    "JEE_RANK_BASIS",
    "JEE_CLASS_XII_ELIGIBILITY",
    "JEE_TIE_BREAK",
    "JEE_SEAT_CATEGORY_RANK_LIST",
}


def _documents_dir() -> Path:
    configured = os.environ.get("JOSAA_DOCUMENTS_DIR")
    if configured:
        return Path(configured)
    return Path(tempfile.gettempdir()) / "opencode" / "josaa"


def _require_documents() -> Path:
    source_dir = _documents_dir()
    missing = [spec.filename for spec in DOCUMENTS if not (source_dir / spec.filename).is_file()]
    if missing:
        pytest.skip(f"Official JoSAA PDF not available in {source_dir}: {', '.join(missing)}")
    return source_dir


def test_seed_creates_sourced_groundwork(db_session: Session, tmp_path: Path) -> None:
    source_dir = _require_documents()

    summary = seed_josaa_groundwork(db_session, source_dir=source_dir, storage_dir=tmp_path)

    assert summary.documents_created == 1
    assert summary.eligibility_rules_created == len(EXPECTED_RULE_CODES)
    assert summary.category_codes_created == len(EXPECTED_CATEGORY_CODES)
    assert summary.quota_codes_created == len(EXPECTED_QUOTA_CODES)
    # The PDF is archived privately, once.
    assert len(list(tmp_path.rglob("*.pdf"))) == 1

    system = db_session.execute(
        select(AdmissionSystem).where(AdmissionSystem.code == "JOSAA")
    ).scalar_one()
    assert system.name == "Joint Seat Allocation Authority"
    assert system.official_url == "https://josaa.nic.in"
    examination = db_session.execute(
        select(Examination).where(Examination.admission_system_id == system.id)
    ).scalar_one()
    assert examination.code == "JEE"
    assert examination.name == "JEE (Main and Advanced)"

    source = db_session.execute(
        select(DataSource).where(DataSource.domain == "josaa.nic.in")
    ).scalar_one()
    assert source.source_type == SourceType.OFFICIAL_AUTHORITY
    assert source.reliability_tier == 1
    assert source.crawl_policy == CrawlPolicy.ALLOWED
    assert source.fetch_method == FetchMethod.STATIC
    assert source.admission_system_id == system.id

    document = db_session.execute(
        select(SourceDocument).where(SourceDocument.data_source_id == source.id)
    ).scalar_one()
    assert document.title == "JoSAA 2026 Business Rules"
    assert document.mime_type == "application/pdf"
    assert document.status == SourceDocumentStatus.FETCHED
    assert document.robots_decision == RobotsDecision.ALLOWED
    assert document.content_hash is not None
    assert document.storage_key == (f"josaa/2026/{document.content_hash[:16]}/{RULES_FILENAME}")
    archived = tmp_path / document.storage_key
    assert archived.is_file()
    assert hashlib.sha256(archived.read_bytes()).hexdigest() == document.content_hash
    assert document.file_size_bytes == archived.stat().st_size

    rules = db_session.execute(select(EligibilityRule)).scalars().all()
    assert {rule.rule_code for rule in rules} == EXPECTED_RULE_CODES
    assert {rule.examination_year for rule in rules} == {2026}
    for rule in rules:
        assert rule.verification_status == VerificationStatus.PENDING_REVIEW
        assert rule.source_document_id == document.id
        assert rule.source_page is not None
        assert rule.source_page.startswith("PDF p")
        assert rule.extraction_method == ExtractionMethod.MANUAL
        assert rule.is_synthetic is False

    categories = db_session.execute(select(CategoryCode)).scalars().all()
    assert {category.code for category in categories} == EXPECTED_CATEGORY_CODES
    assert all(category.needs_verification for category in categories)
    assert all(category.source_document_id == document.id for category in categories)
    assert all(category.source_page for category in categories)

    quotas = db_session.execute(select(QuotaCode)).scalars().all()
    assert {quota.code for quota in quotas} == EXPECTED_QUOTA_CODES
    assert all(quota.needs_verification for quota in quotas)
    assert all(quota.is_active for quota in quotas)
    assert all(quota.source_document_id == document.id for quota in quotas)
    by_code = {quota.code: quota for quota in quotas}
    assert by_code["AI"].canonical_label == "All India quota"
    assert by_code["HS"].canonical_label == "Home State quota"
    assert by_code["OS"].canonical_label == "Other States Quota"


def test_seed_is_idempotent(db_session: Session, tmp_path: Path) -> None:
    source_dir = _require_documents()

    seed_josaa_groundwork(db_session, source_dir=source_dir, storage_dir=tmp_path)
    second = seed_josaa_groundwork(db_session, source_dir=source_dir, storage_dir=tmp_path)

    assert second.admission_systems_created == 0
    assert second.examinations_created == 0
    assert second.data_sources_created == 0
    assert second.documents_created == 0
    assert second.eligibility_rules_created == 0
    assert second.eligibility_rules_reused == len(EXPECTED_RULE_CODES)
    assert second.category_codes_created == 0
    assert second.category_codes_reused == len(EXPECTED_CATEGORY_CODES)
    assert second.quota_codes_created == 0
    assert second.quota_codes_reused == len(EXPECTED_QUOTA_CODES)

    assert len(db_session.execute(select(EligibilityRule)).scalars().all()) == len(
        EXPECTED_RULE_CODES
    )
    assert len(db_session.execute(select(CategoryCode)).scalars().all()) == len(
        EXPECTED_CATEGORY_CODES
    )
    assert len(db_session.execute(select(QuotaCode)).scalars().all()) == len(EXPECTED_QUOTA_CODES)
    assert len(list(tmp_path.rglob("*.pdf"))) == 1
