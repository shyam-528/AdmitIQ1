"""Load versioned TNEA rules from the database and parse them.

Rules are append-only ``eligibility_rules`` rows: the latest visible row for a
system, year and rule code wins (ordered by ``created_at`` then ``id``). Only
system-wide rules (no college or course scope) are loaded, and only rows whose
verification status is ``pending_review``, ``approved`` or ``auto_verified`` -
a rejected or superseded version is never used, even when it is newer. In
production, synthetic fixture rules are excluded like every other public read.
A rule is *confirmed* only when its verification status is ``approved`` or
``auto_verified``; a pending rule stays visible but unconfirmed.

The parsers are the pure dataclasses from :mod:`app.domain.tnea.rules` - this
module only moves stored JSON into them, never fills a missing value.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.models import AdmissionSystem, EligibilityRule
from app.db.models.enums import VerificationStatus
from app.domain.tnea.rules import (
    CutoffFormula,
    InterSeMerit,
    MinimumEligibility,
    TneaRuleError,
)
from app.services.visibility import exclude_synthetic

TNEA_SYSTEM_CODE = "TNEA"
TNEA_CUTOFF_FORMULA = "TNEA_CUTOFF_FORMULA"
TNEA_MINIMUM_ELIGIBILITY = "TNEA_MINIMUM_ELIGIBILITY"
TNEA_NORMALISATION = "TNEA_NORMALISATION"
TNEA_INTER_SE_MERIT = "TNEA_INTER_SE_MERIT"

#: Every rule the TNEA student calculation uses, in a stable order.
TNEA_RULE_CODES: tuple[str, ...] = (
    TNEA_CUTOFF_FORMULA,
    TNEA_MINIMUM_ELIGIBILITY,
    TNEA_NORMALISATION,
    TNEA_INTER_SE_MERIT,
)

CONFIRMED_STATUSES = (VerificationStatus.APPROVED, VerificationStatus.AUTO_VERIFIED)

#: Positive whitelist of statuses a student-facing rule may come from.
#: REJECTED and SUPERSEDED rows are never loaded.
VISIBLE_RULE_STATUSES = (
    VerificationStatus.PENDING_REVIEW,
    VerificationStatus.APPROVED,
    VerificationStatus.AUTO_VERIFIED,
)


class RuleNotAvailableError(Exception):
    """No rule row exists for a system, year and rule code."""

    def __init__(self, *, examination_year: int, rule_code: str) -> None:
        self.examination_year = examination_year
        self.rule_code = rule_code
        super().__init__(
            f"No {rule_code} rule is available for {TNEA_SYSTEM_CODE} {examination_year}."
        )


class InvalidRuleError(Exception):
    """The stored rule value is malformed and cannot be parsed."""

    def __init__(self, *, examination_year: int, rule_code: str, reason: str) -> None:
        self.examination_year = examination_year
        self.rule_code = rule_code
        self.reason = reason
        super().__init__(
            f"The {rule_code} rule for {TNEA_SYSTEM_CODE} {examination_year} is invalid: {reason}"
        )


@dataclass(frozen=True)
class LoadedRule:
    """One stored rule version with its provenance and confirmation state."""

    id: uuid.UUID
    rule_code: str
    examination_year: int
    value: dict[str, Any]
    confirmed: bool
    source_url: str | None
    source_page: str | None
    verified_at: datetime | None


@dataclass(frozen=True)
class RuleSource:
    """Where one rule came from, for the API to cite."""

    rule_code: str
    source_url: str | None
    source_page: str | None
    verified_at: datetime | None
    confirmed: bool


@dataclass(frozen=True)
class NormalisationRule:
    """The board-normalisation rule, kept as text because AdmitIQ never normalises.

    The official rule describes equating other boards to the Tamil Nadu State
    Board pattern. No calculator applies it, so only its ``method`` is parsed;
    the full value stays available verbatim.
    """

    method: str
    value: Mapping[str, Any]

    @classmethod
    def from_rule_value(cls, mapping: Mapping[str, Any]) -> NormalisationRule:
        method = mapping.get("method")
        if not isinstance(method, str) or not method.strip():
            raise TneaRuleError("Normalisation rule is missing: method.")
        return cls(method=method.strip(), value=MappingProxyType(dict(mapping)))


@dataclass(frozen=True)
class TneaRuleSet:
    """Every parsed rule the TNEA student calculation needs for one year."""

    examination_year: int
    cutoff_formula: CutoffFormula
    minimum_eligibility: MinimumEligibility
    normalisation: NormalisationRule
    inter_se_merit: InterSeMerit
    rules: tuple[LoadedRule, ...]

    @property
    def confirmed(self) -> bool:
        """True only when every rule used was approved or auto-verified."""
        return all(rule.confirmed for rule in self.rules)

    @property
    def sources(self) -> tuple[RuleSource, ...]:
        """The source document, page and verification date behind each rule."""
        return tuple(
            RuleSource(
                rule_code=rule.rule_code,
                source_url=rule.source_url,
                source_page=rule.source_page,
                verified_at=rule.verified_at,
                confirmed=rule.confirmed,
            )
            for rule in self.rules
        )

    def rule(self, rule_code: str) -> LoadedRule:
        """The loaded row for ``rule_code`` (KeyError if it was not loaded)."""
        for rule in self.rules:
            if rule.rule_code == rule_code:
                return rule
        raise KeyError(rule_code)


def load_latest_rule(
    session: Session,
    system_code: str,
    examination_year: int,
    rule_code: str,
    *,
    settings: Settings,
) -> LoadedRule:
    """Return the latest visible rule row for the system and year.

    Only system-wide rules are considered: a college- or course-scoped row is
    a different kind of rule and never shadows the system rule. The status is a
    positive whitelist (pending, approved, auto-verified), so a newer rejected
    version cannot hide an older usable one. Ordering is ``created_at``
    descending then ``id`` descending, so two versions inserted in the same
    transaction still resolve deterministically. Synthetic rules are excluded
    when ``ENV=production``.
    """
    statement = (
        select(EligibilityRule)
        .join(AdmissionSystem, EligibilityRule.admission_system_id == AdmissionSystem.id)
        .where(
            func.upper(AdmissionSystem.code) == system_code.strip().upper(),
            EligibilityRule.examination_year == examination_year,
            EligibilityRule.rule_code == rule_code,
            EligibilityRule.verification_status.in_(VISIBLE_RULE_STATUSES),
            EligibilityRule.college_id.is_(None),
            EligibilityRule.course_id.is_(None),
        )
        .order_by(EligibilityRule.created_at.desc(), EligibilityRule.id.desc())
        .limit(1)
    )
    statement = exclude_synthetic(statement, EligibilityRule.is_synthetic, settings)
    rule = session.execute(statement).scalar_one_or_none()
    if rule is None:
        raise RuleNotAvailableError(examination_year=examination_year, rule_code=rule_code)
    return LoadedRule(
        id=rule.id,
        rule_code=rule.rule_code,
        examination_year=rule.examination_year,
        value=dict(rule.rule_value),
        confirmed=rule.verification_status in CONFIRMED_STATUSES,
        source_url=rule.source_document.url,
        source_page=rule.source_page,
        verified_at=rule.verified_at,
    )


def _parse_rule[T](rule: LoadedRule, parser: Callable[[Mapping[str, Any]], T]) -> T:
    """Parse one rule value, turning a malformed value into a typed error."""
    try:
        return parser(rule.value)
    except TneaRuleError as exc:
        raise InvalidRuleError(
            examination_year=rule.examination_year,
            rule_code=rule.rule_code,
            reason=str(exc),
        ) from exc


def load_tnea_rules(session: Session, examination_year: int, *, settings: Settings) -> TneaRuleSet:
    """Load and parse every TNEA rule for one examination year.

    Raises :class:`RuleNotAvailableError` for a missing rule (2024 is
    intentionally not seeded) and :class:`InvalidRuleError` for a malformed one.
    """
    loaded = {
        rule_code: load_latest_rule(
            session, TNEA_SYSTEM_CODE, examination_year, rule_code, settings=settings
        )
        for rule_code in TNEA_RULE_CODES
    }
    return TneaRuleSet(
        examination_year=examination_year,
        cutoff_formula=_parse_rule(loaded[TNEA_CUTOFF_FORMULA], CutoffFormula.from_rule_value),
        minimum_eligibility=_parse_rule(
            loaded[TNEA_MINIMUM_ELIGIBILITY], MinimumEligibility.from_rule_value
        ),
        normalisation=_parse_rule(loaded[TNEA_NORMALISATION], NormalisationRule.from_rule_value),
        inter_se_merit=_parse_rule(loaded[TNEA_INTER_SE_MERIT], InterSeMerit.from_rule_value),
        rules=tuple(loaded[rule_code] for rule_code in TNEA_RULE_CODES),
    )
