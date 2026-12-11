"""The NEET groundwork seed: MCC structure only, Tamil Nadu provenance and idempotency.

Core tests use obviously synthetic placeholder PDFs, so rules, provenance,
privacy and idempotency run everywhere, including CI, without private files.
Only ``test_real_prospectuses_match_the_archive`` needs the official Tamil Nadu
MBBS/BDS prospectus PDFs: it takes them from ``NEET_DOCUMENTS_DIR`` when set,
otherwise from ``<system temp dir>/opencode/tn``, and skips when they are absent.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import seed_neet_groundwork as seed_module
from app.db.models import (
    AdmissionRecord,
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
    MetricType,
    RobotsDecision,
    SourceDocumentStatus,
    SourceType,
    VerificationStatus,
)
from app.db.seed_neet_groundwork import (
    DOCUMENTS,
    MCC_CODE,
    TN_SYSTEM_CODE,
    SeedSummary,
    seed_neet_groundwork,
)

EXPECTED_RULE_CODES = {
    "NEET_QUALIFYING_PERCENTILE",
    "TN_NATIVITY_REQUIREMENT",
    "TN_COMMUNAL_RESERVATION",
    "PWD_RESERVATION",
    "GOVT_SCHOOL_7_5_RESERVATION",
    "EXSERVICEMEN_SEATS",
    "SPORTS_SEATS",
    "GOVT_QUOTA_DEFINITION",
    "MANAGEMENT_QUOTA_DEFINITION",
    "NRI_QUOTA_DEFINITION",
    "AGE_LIMIT",
    "SERVICE_BOND",
}
EXPECTED_CATEGORY_CODES = {"OC", "BC", "BCM", "MBC_DNC", "SC", "SCA", "ST"}
EXPECTED_QUOTA_CODES = {
    "GQ",
    "MQ",
    "NRI",
    "PWD",
    "EXSERVICEMEN",
    "SPORTS",
    "GOVT_SCHOOL_7_5",
}
EXPECTED_ROUND_CODES = {"ROUND_1", "ROUND_2", "ROUND_3", "STRAY"}
EXPECTED_RULE_YEARS = {2024, 2025}

NEET_METRICS = {
    MetricType.NEET_SCORE,
    MetricType.NEET_AIR,
    MetricType.NEET_CATEGORY_RANK,
    MetricType.MCC_CLOSING_RANK,
    MetricType.STATE_COUNSELLING_RANK,
}
JEE_METRICS = {
    MetricType.JEE_MAIN_PERCENTILE,
    MetricType.JEE_MAIN_RANK,
    MetricType.JEE_ADVANCED_RANK,
    MetricType.JOSAA_CLOSING_RANK,
}

# Candidate application numbers look like "26UG12345"; identity fields would
# name the candidate. The seed must never store either.
APPLICATION_NUMBER_PATTERN = re.compile(r"\b\d{2}UG\d{2,}\b")
CANDIDATE_IDENTITY_PATTERN = re.compile(
    r"(?i)\b(candidate\s*name|name\s*of\s*(the\s*)?candidate|app(?:lication)?\.?\s*no|s/o|d/o)\b"
)


def _real_documents_dir() -> Path:
    configured = os.environ.get("NEET_DOCUMENTS_DIR")
    if configured:
        return Path(configured)
    return Path(tempfile.gettempdir()) / "opencode" / "tn"


def _synthetic_documents_dir(tmp_path: Path) -> Path:
    """Obviously fake placeholder PDFs so core tests need no private files."""
    source_dir = tmp_path / "source"
    source_dir.mkdir(exist_ok=True)
    for spec in DOCUMENTS:
        (source_dir / spec.filename).write_bytes(
            b"%PDF-1.4\n% synthetic test fixture - not an official document\n"
            + spec.filename.encode()
        )
    return source_dir


def _seed(session: Session, storage_dir: Path, source_dir: Path) -> SeedSummary:
    return seed_neet_groundwork(session, source_dir=source_dir, storage_dir=storage_dir)


def _system(session: Session, code: str) -> AdmissionSystem:
    return session.execute(select(AdmissionSystem).where(AdmissionSystem.code == code)).scalar_one()


def _examinations(session: Session, system: AdmissionSystem) -> list[Examination]:
    return list(
        session.execute(select(Examination).where(Examination.admission_system_id == system.id))
        .scalars()
        .all()
    )


def _rows_for_system(session: Session, model: type[Any], system: AdmissionSystem) -> list[Any]:
    return list(
        session.execute(select(model).where(model.admission_system_id == system.id)).scalars().all()
    )


def _count(session: Session, model: type[Any]) -> int:
    return int(session.execute(select(func.count(model.id))).scalar_one())


def test_mcc_and_tn_are_distinct_systems_with_own_examinations(
    db_session: Session, tmp_path: Path
) -> None:
    _seed(db_session, tmp_path, _synthetic_documents_dir(tmp_path))

    mcc = _system(db_session, MCC_CODE)
    tn = _system(db_session, TN_SYSTEM_CODE)
    assert mcc.id != tn.id
    assert mcc.name == "Medical Counselling Committee"
    assert mcc.official_url == "https://mcc.nic.in"
    assert tn.name == (
        "Selection Committee, Directorate of Medical Education and Research, Tamil Nadu"
    )
    assert tn.official_url == "https://tnmedicalselection.net"

    mcc_examinations = _examinations(db_session, mcc)
    tn_examinations = _examinations(db_session, tn)
    assert len(mcc_examinations) == 1
    assert len(tn_examinations) == 1
    assert mcc_examinations[0].id != tn_examinations[0].id
    for examination in (mcc_examinations[0], tn_examinations[0]):
        assert examination.code == "NEET"
        assert examination.name == "NEET (UG)"
        assert examination.conducting_body == "National Testing Agency"


def test_mcc_has_structure_only(db_session: Session, tmp_path: Path) -> None:
    summary = _seed(db_session, tmp_path, _synthetic_documents_dir(tmp_path))
    mcc = _system(db_session, MCC_CODE)

    assert "MCC: structure only - data not available" in summary.render()
    for model in (DataSource, CategoryCode, QuotaCode, CounsellingRound):
        assert _rows_for_system(db_session, model, mcc) == []
    assert _count(db_session, AdmissionRecord) == 0


def test_tn_documents_are_archived_with_real_hashes(db_session: Session, tmp_path: Path) -> None:
    _seed(db_session, tmp_path, _synthetic_documents_dir(tmp_path))
    tn = _system(db_session, TN_SYSTEM_CODE)

    source = db_session.execute(
        select(DataSource).where(DataSource.domain == "tnmedicalselection.net")
    ).scalar_one()
    assert source.admission_system_id == tn.id
    assert source.name == "Tamil Nadu Selection Committee (DME)"
    assert source.base_url == "https://tnmedicalselection.net"
    assert source.source_type == SourceType.OFFICIAL_AUTHORITY
    assert source.reliability_tier == 1
    assert source.crawl_policy == CrawlPolicy.MANUAL_ONLY
    assert source.fetch_method == FetchMethod.STATIC

    documents = db_session.execute(select(SourceDocument)).scalars().all()
    assert len(documents) == len(DOCUMENTS)
    by_url = {document.url: document for document in documents}
    for spec in DOCUMENTS:
        document = by_url[spec.url]
        assert document.data_source_id == source.id
        assert document.mime_type == "application/pdf"
        assert document.status == SourceDocumentStatus.FETCHED
        assert document.robots_decision == RobotsDecision.ALLOWED
        assert document.content_hash is not None
        assert document.storage_key == (
            f"neet/tn/{spec.session_label}/{document.content_hash[:16]}/{spec.filename}"
        )
        archived = tmp_path / document.storage_key
        assert archived.is_file()
        assert hashlib.sha256(archived.read_bytes()).hexdigest() == document.content_hash
        assert document.file_size_bytes == archived.stat().st_size


def test_tn_rules_are_pending_with_provenance(db_session: Session, tmp_path: Path) -> None:
    _seed(db_session, tmp_path, _synthetic_documents_dir(tmp_path))
    tn = _system(db_session, TN_SYSTEM_CODE)
    documents_by_year = {
        spec.year: document
        for spec in DOCUMENTS
        for document in db_session.execute(
            select(SourceDocument).where(SourceDocument.url == spec.url)
        ).scalars()
    }

    rules = (
        db_session.execute(
            select(EligibilityRule).where(EligibilityRule.admission_system_id == tn.id)
        )
        .scalars()
        .all()
    )
    assert len(rules) == len(EXPECTED_RULE_CODES) * len(EXPECTED_RULE_YEARS)
    assert {rule.rule_code for rule in rules} == EXPECTED_RULE_CODES
    assert {rule.examination_year for rule in rules} == EXPECTED_RULE_YEARS
    for rule in rules:
        assert rule.verification_status == VerificationStatus.PENDING_REVIEW
        assert rule.source_document_id == documents_by_year[rule.examination_year].id
        assert rule.source_page
        assert rule.extraction_method == ExtractionMethod.MANUAL
        assert rule.is_synthetic is False
        assert rule.raw_row

    by_code = {(rule.rule_code, rule.examination_year): rule for rule in rules}
    reservation = by_code[("TN_COMMUNAL_RESERVATION", 2025)]
    assert reservation.rule_value["OC"] == 31
    assert reservation.rule_value["BC"] == 30
    assert reservation.rule_value["BC_muslim_within_BC"] == 3.5
    assert reservation.rule_value["MBC"] == 20
    assert reservation.rule_value["SC"] == 18
    assert reservation.rule_value["SC_arunthathiyar_share_of_SC"] == 16
    # The 16% is a share of the SC quota, not of all seats: the top-level
    # reservation percentages already sum to 100 without it.
    assert sum(reservation.rule_value[key] for key in ("OC", "BC", "MBC", "SC", "ST")) == 100
    assert reservation.rule_value["ST"] == 1
    bond = by_code[("SERVICE_BOND", 2025)]
    assert bond.rule_value["rural_service_years"] == 5
    assert bond.rule_value["breach_penalty_inr"] == 500000
    assert bond.rule_value["discontinuation_penalty_inr"] == 1000000


def test_tn_categories_and_quotas_need_verification(db_session: Session, tmp_path: Path) -> None:
    _seed(db_session, tmp_path, _synthetic_documents_dir(tmp_path))
    tn = _system(db_session, TN_SYSTEM_CODE)

    categories = (
        db_session.execute(select(CategoryCode).where(CategoryCode.admission_system_id == tn.id))
        .scalars()
        .all()
    )
    assert {category.code for category in categories} == EXPECTED_CATEGORY_CODES
    for category in categories:
        assert category.needs_verification is True
        assert category.source_document_id is not None
        assert category.source_page

    quotas = (
        db_session.execute(select(QuotaCode).where(QuotaCode.admission_system_id == tn.id))
        .scalars()
        .all()
    )
    assert {quota.code for quota in quotas} == EXPECTED_QUOTA_CODES
    for quota in quotas:
        assert quota.needs_verification is True
        assert quota.is_active is True
        assert quota.source_document_id is not None
        assert quota.source_page


def test_tn_rounds_are_pending_with_null_dates(db_session: Session, tmp_path: Path) -> None:
    _seed(db_session, tmp_path, _synthetic_documents_dir(tmp_path))
    tn = _system(db_session, TN_SYSTEM_CODE)

    rounds = (
        db_session.execute(
            select(CounsellingRound).where(CounsellingRound.admission_system_id == tn.id)
        )
        .scalars()
        .all()
    )
    assert Counter(round_row.examination_year for round_row in rounds) == {2024: 4, 2025: 4}
    assert {round_row.round_code for round_row in rounds} == EXPECTED_ROUND_CODES
    for round_row in rounds:
        assert round_row.verification_status == VerificationStatus.PENDING_REVIEW
        assert round_row.source_document_id is not None
        assert round_row.starts_at is None
        assert round_row.ends_at is None
        assert round_row.counselling_authority == "Selection Committee, DME, Tamil Nadu"
        assert round_row.is_synthetic is False


def test_tn_and_mcc_share_no_rows(db_session: Session, tmp_path: Path) -> None:
    _seed(db_session, tmp_path, _synthetic_documents_dir(tmp_path))
    mcc = _system(db_session, MCC_CODE)
    tn = _system(db_session, TN_SYSTEM_CODE)

    for model in (CategoryCode, QuotaCode, CounsellingRound):
        mcc_rows = _rows_for_system(db_session, model, mcc)
        tn_rows = _rows_for_system(db_session, model, tn)
        assert mcc_rows == []
        assert tn_rows
        assert {row.admission_system_id for row in tn_rows} == {tn.id}

    mcc_sources = (
        db_session.execute(select(DataSource).where(DataSource.admission_system_id == mcc.id))
        .scalars()
        .all()
    )
    assert mcc_sources == []
    tn_source_ids = {
        source.id
        for source in db_session.execute(
            select(DataSource).where(DataSource.admission_system_id == tn.id)
        ).scalars()
    }
    documents = db_session.execute(select(SourceDocument)).scalars().all()
    assert documents
    assert {document.data_source_id for document in documents} <= tn_source_ids


def _seeded_texts(session: Session) -> list[str]:
    texts: list[str] = []
    for rule in session.execute(select(EligibilityRule)).scalars():
        texts.extend(
            [
                rule.description or "",
                rule.source_page or "",
                json.dumps(rule.raw_row),
                json.dumps(rule.rule_value),
            ]
        )
    for category in session.execute(select(CategoryCode)).scalars():
        texts.extend(
            [category.canonical_label, category.description or "", json.dumps(category.aliases)]
        )
    for quota in session.execute(select(QuotaCode)).scalars():
        texts.extend([quota.canonical_label, quota.description or "", json.dumps(quota.aliases)])
    for round_row in session.execute(select(CounsellingRound)).scalars():
        texts.extend(
            [
                round_row.round_name or "",
                round_row.counselling_authority or "",
                json.dumps(round_row.details),
            ]
        )
    for document in session.execute(select(SourceDocument)).scalars():
        texts.extend([document.title or "", document.url, document.storage_key or ""])
    return texts


def test_privacy_no_candidate_identity_is_stored(db_session: Session, tmp_path: Path) -> None:
    _seed(db_session, tmp_path, _synthetic_documents_dir(tmp_path))

    for text in _seeded_texts(db_session):
        assert not APPLICATION_NUMBER_PATTERN.search(text), text
        assert not CANDIDATE_IDENTITY_PATTERN.search(text), text
    # The seed never creates admission records (and so never imports allotment lists).
    assert db_session.execute(select(func.count(AdmissionRecord.id))).scalar_one() == 0


def test_metric_families_are_disjoint() -> None:
    assert set(MetricType) >= NEET_METRICS
    assert set(MetricType) >= JEE_METRICS
    assert NEET_METRICS.isdisjoint(JEE_METRICS)
    assert MetricType.TNEA_CUTOFF_MARK not in NEET_METRICS
    assert MetricType.TNEA_CUTOFF_MARK not in JEE_METRICS


def test_real_prospectuses_match_the_archive(db_session: Session, tmp_path: Path) -> None:
    """Optional: with the official PDFs present, the archived copy is byte-identical."""
    source_dir = _real_documents_dir()
    missing = [spec.filename for spec in DOCUMENTS if not (source_dir / spec.filename).is_file()]
    if missing:
        pytest.skip(
            f"Official Tamil Nadu prospectus PDFs not available in {source_dir}: "
            f"{', '.join(missing)}"
        )

    _seed(db_session, tmp_path, source_dir)

    by_url = {
        document.url: document
        for document in db_session.execute(select(SourceDocument)).scalars().all()
    }
    for spec in DOCUMENTS:
        document = by_url[spec.url]
        storage_key = document.storage_key
        assert storage_key is not None
        archived = tmp_path / storage_key
        assert hashlib.sha256(archived.read_bytes()).hexdigest() == document.content_hash
        assert (
            hashlib.sha256((source_dir / spec.filename).read_bytes()).hexdigest()
            == document.content_hash
        )


def test_seed_is_idempotent(db_session: Session, tmp_path: Path) -> None:
    _seed(db_session, tmp_path, _synthetic_documents_dir(tmp_path))
    second = _seed(db_session, tmp_path, _synthetic_documents_dir(tmp_path))

    assert second.admission_systems_created == 0
    assert second.examinations_created == 0
    assert second.data_sources_created == 0
    assert second.documents_created == 0
    assert second.eligibility_rules_created == 0
    assert second.eligibility_rules_reused == (len(EXPECTED_RULE_CODES) * len(EXPECTED_RULE_YEARS))
    assert second.category_codes_created == 0
    assert second.quota_codes_created == 0
    assert second.counselling_rounds_created == 0
    assert second.counselling_rounds_reused == 8

    counts = {
        model: _count(db_session, model)
        for model in (
            AdmissionSystem,
            Examination,
            DataSource,
            SourceDocument,
            EligibilityRule,
            CategoryCode,
            QuotaCode,
            CounsellingRound,
        )
    }
    assert counts[AdmissionSystem] == 2
    assert counts[Examination] == 2
    assert counts[DataSource] == 1
    assert counts[SourceDocument] == len(DOCUMENTS)
    assert counts[EligibilityRule] == len(EXPECTED_RULE_CODES) * len(EXPECTED_RULE_YEARS)
    assert counts[CategoryCode] == len(EXPECTED_CATEGORY_CODES)
    assert counts[QuotaCode] == len(EXPECTED_QUOTA_CODES)
    assert counts[CounsellingRound] == 8


def test_changed_rule_content_creates_a_new_version(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(db_session, tmp_path, _synthetic_documents_dir(tmp_path))
    original = seed_module.RULES[0]
    changed = replace(original, rule_value={**original.rule_value, "review_marker": "changed"})
    monkeypatch.setattr(seed_module, "RULES", (changed, *seed_module.RULES[1:]))

    summary = _seed(db_session, tmp_path, _synthetic_documents_dir(tmp_path))

    assert summary.eligibility_rules_created == len(EXPECTED_RULE_YEARS)
    assert summary.eligibility_rules_superseded == len(EXPECTED_RULE_YEARS)
    versions = (
        db_session.execute(
            select(EligibilityRule).where(EligibilityRule.rule_code == original.rule_code)
        )
        .scalars()
        .all()
    )
    assert len(versions) == len(EXPECTED_RULE_YEARS) * 2
    assert sum(
        1 for rule in versions if rule.verification_status == VerificationStatus.SUPERSEDED
    ) == len(EXPECTED_RULE_YEARS)
    assert sum(
        1 for rule in versions if rule.verification_status == VerificationStatus.PENDING_REVIEW
    ) == len(EXPECTED_RULE_YEARS)
