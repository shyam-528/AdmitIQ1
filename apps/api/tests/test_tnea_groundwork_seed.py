"""The TNEA groundwork seed: complete rows, provenance and idempotency.

These tests need the six official TNEA PDFs. They come from
``TNEA_DOCUMENTS_DIR`` when set, otherwise from
``<system temp dir>/opencode/tnea``. Without the PDFs (for example in CI) the
tests skip instead of failing.
"""

from __future__ import annotations

import os
import tempfile
from collections import Counter
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import (
    CategoryCode,
    CounsellingRound,
    EligibilityRule,
    QuotaCode,
)
from app.db.models.enums import ExtractionMethod, VerificationStatus
from app.db.seed_tnea_groundwork import DOCUMENTS, seed_tnea_groundwork

EXPECTED_CATEGORY_CODES = {"OC", "BC", "BCM", "MBC_DNC", "SC", "SCA", "ST"}
EXPECTED_QUOTA_CODES = {"GENERAL", "GOVT_7_5", "VOCATIONAL", "GOVT_VOCATIONAL"}
EXPECTED_RULE_CODES = {
    "TNEA_CUTOFF_FORMULA",
    "TNEA_NORMALISATION",
    "TNEA_INTER_SE_MERIT",
    "TNEA_MINIMUM_ELIGIBILITY",
}


def _documents_dir() -> Path:
    configured = os.environ.get("TNEA_DOCUMENTS_DIR")
    if configured:
        return Path(configured)
    return Path(tempfile.gettempdir()) / "opencode" / "tnea"


def _require_documents() -> Path:
    source_dir = _documents_dir()
    missing = [spec.filename for spec in DOCUMENTS if not (source_dir / spec.filename).is_file()]
    if missing:
        pytest.skip(f"Official TNEA PDFs not available in {source_dir}: {', '.join(missing)}")
    return source_dir


def test_seed_creates_sourced_groundwork(db_session: Session, tmp_path: Path) -> None:
    source_dir = _require_documents()

    summary = seed_tnea_groundwork(db_session, source_dir=source_dir, storage_dir=tmp_path)

    assert summary.documents_created == len(DOCUMENTS)
    assert summary.eligibility_rules_created == 8
    assert summary.category_codes_created == 7
    assert summary.counselling_rounds_created == 9
    assert summary.quota_codes_created == 4
    # Every PDF is archived privately, once.
    assert len(list(tmp_path.rglob("*.pdf"))) == len(DOCUMENTS)

    rules = db_session.execute(select(EligibilityRule)).scalars().all()
    assert len(rules) == 8
    assert {rule.rule_code for rule in rules} == EXPECTED_RULE_CODES
    assert {rule.examination_year for rule in rules} == {2025, 2026}
    for rule in rules:
        assert rule.verification_status == VerificationStatus.PENDING_REVIEW
        assert rule.source_document_id is not None
        assert rule.source_page
        assert rule.extraction_method == ExtractionMethod.MANUAL
        assert rule.is_synthetic is False

    categories = db_session.execute(select(CategoryCode)).scalars().all()
    assert {category.code for category in categories} == EXPECTED_CATEGORY_CODES
    assert all(category.needs_verification for category in categories)
    assert all(category.source_document_id is not None for category in categories)
    assert all(category.source_page == "3" for category in categories)

    rounds = db_session.execute(select(CounsellingRound)).scalars().all()
    assert Counter(round.examination_year for round in rounds) == {2024: 3, 2025: 3, 2026: 3}
    for round_row in rounds:
        assert round_row.verification_status == VerificationStatus.PENDING_REVIEW
        assert round_row.source_document_id is not None
        # The schedules list several date ranges per round, so no single
        # start/end is stored.
        assert round_row.starts_at is None
        assert round_row.ends_at is None

    assert db_session.execute(select(func.count(QuotaCode.id))).scalar_one() == 4
    quotas = db_session.execute(select(QuotaCode)).scalars().all()
    assert {quota.code for quota in quotas} == EXPECTED_QUOTA_CODES
    for quota in quotas:
        assert quota.needs_verification
        assert quota.is_active
        assert quota.source_document_id is not None
        assert quota.source_page in {"4", "5", "6", "7"}
    by_code = {quota.code: quota for quota in quotas}
    # The canonical labels are the exact 2026 schedule table headings.
    assert by_code["GENERAL"].canonical_label == "GENERAL RANK"
    assert by_code["GOVT_7_5"].canonical_label == "GOVT GENERAL RANK"
    assert by_code["VOCATIONAL"].canonical_label == "VOCATIONAL GENERAL RANK"
    assert by_code["GOVT_VOCATIONAL"].canonical_label == "GOVT VOCATIONAL GENERAL RANK"
    assert by_code["GENERAL"].aliases == ["Academic"]
    assert by_code["GOVT_7_5"].aliases == ["Govt. School 7.5% Category"]


def test_seed_is_idempotent(db_session: Session, tmp_path: Path) -> None:
    source_dir = _require_documents()

    seed_tnea_groundwork(db_session, source_dir=source_dir, storage_dir=tmp_path)
    second = seed_tnea_groundwork(db_session, source_dir=source_dir, storage_dir=tmp_path)

    assert second.admission_systems_created == 0
    assert second.examinations_created == 0
    assert second.data_sources_created == 0
    assert second.documents_created == 0
    assert second.eligibility_rules_created == 0
    assert second.category_codes_created == 0
    assert second.counselling_rounds_created == 0
    assert second.quota_codes_created == 0
    assert second.quota_codes_reused == 4

    assert len(db_session.execute(select(EligibilityRule)).scalars().all()) == 8
    assert len(db_session.execute(select(CategoryCode)).scalars().all()) == 7
    assert len(db_session.execute(select(CounsellingRound)).scalars().all()) == 9
    assert len(db_session.execute(select(QuotaCode)).scalars().all()) == 4
    assert len(list(tmp_path.rglob("*.pdf"))) == len(DOCUMENTS)
