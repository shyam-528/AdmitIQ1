"""Unit tests for deterministic band assignment and explanations."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from app.engine.banding import BandingThresholds, assign_band
from app.engine.comparison import compare_to_closing
from app.engine.explanation import build_explanation
from app.engine.types import (
    Band,
    ComparableRecord,
    ComparisonResult,
    MarginUnit,
    MetricDirection,
    QualityFlag,
)

VERIFIED = datetime(2026, 6, 1, tzinfo=UTC)
MARKS = MetricDirection.HIGHER_IS_BETTER

# The shipped TNEA / TNEA_CUTOFF_MARK values (provisional, Phase 8 calibration).
THRESHOLDS = BandingThresholds(
    likely_margin=Decimal("5.0"),
    likely_earlier_tolerance=Decimal("2.0"),
    max_earlier_weak_years=0,
    possible_band=Decimal("5.0"),
    ambitious_limit=Decimal("15.0"),
    recency_weights=(Decimal("1.0"), Decimal("0.6"), Decimal("0.3")),
    volatility_threshold=Decimal("10.0"),
    minimum_years_for_likely=2,
)


def record(
    year: int, closing: str, *, round_code: str = "4", record_id: str | None = None
) -> ComparableRecord:
    """A clearly synthetic comparable record from the Test Institute of Technology."""
    return ComparableRecord(
        record_id=record_id or f"tit-{year}-r{round_code}",
        year=year,
        round_code=round_code,
        closing_value=Decimal(closing),
        source_url=f"https://test-institute.example.test/cutoffs/{year}",
        source_page="Table 4",
        verified_at=VERIFIED,
    )


def compare(student: str, records: list[ComparableRecord]) -> ComparisonResult | None:
    return compare_to_closing(
        Decimal(student),
        records,
        MARKS,
        THRESHOLDS.recency_weights,
        THRESHOLDS.volatility_threshold,
    )


def band(student: str, records: list[ComparableRecord]) -> Band:
    return assign_band(compare(student, records), THRESHOLDS).band


GOLDEN_RECORDS = [record(2025, "170"), record(2024, "165"), record(2023, "160")]


# --- the four assignable bands ------------------------------------------------


def test_likely_needs_a_comfortable_latest_margin() -> None:
    decision = assign_band(compare("180", GOLDEN_RECORDS), THRESHOLDS)

    assert decision.band is Band.LIKELY
    assert decision.margin == Decimal(10)
    assert decision.margin_unit is MarginUnit.POINTS
    assert decision.flags == ()


def test_possible_within_the_possible_band() -> None:
    assert band("172", GOLDEN_RECORDS) is Band.POSSIBLE


def test_ambitious_within_the_ambitious_limit() -> None:
    assert band("160", GOLDEN_RECORDS) is Band.AMBITIOUS


def test_hidden_beyond_the_ambitious_limit() -> None:
    assert band("150", GOLDEN_RECORDS) is Band.HIDDEN


@pytest.mark.parametrize(
    ("student", "expected"),
    [
        ("165", Band.POSSIBLE),  # latest margin exactly -5
        ("155", Band.AMBITIOUS),  # latest margin exactly -15
        ("154.999", Band.HIDDEN),
    ],
)
def test_band_boundaries_are_inclusive(student: str, expected: Band) -> None:
    # The weak 2024 year keeps Likely out of reach, so only the lower bands apply.
    records = [record(2025, "170"), record(2024, "190")]

    assert band(student, records) is expected


def test_likely_at_the_exact_margin_boundary() -> None:
    # Latest margin is exactly likely_margin (5.0): the comparison is inclusive.
    records = [record(2025, "170"), record(2024, "160")]
    decision = assign_band(compare("175", records), THRESHOLDS)

    assert decision.band is Band.LIKELY
    assert decision.margin == Decimal("5.0")


def test_just_below_the_likely_margin_is_possible() -> None:
    records = [record(2025, "170"), record(2024, "160")]
    decision = assign_band(compare("174.999", records), THRESHOLDS)

    assert decision.band is Band.POSSIBLE


# --- single-year cap ----------------------------------------------------------


@pytest.mark.parametrize(
    ("student", "expected"),
    [
        ("200", Band.POSSIBLE),
        ("160", Band.AMBITIOUS),
        ("150", Band.HIDDEN),
    ],
)
def test_single_year_is_never_likely_and_always_limited(student: str, expected: Band) -> None:
    decision = assign_band(compare(student, [record(2025, "170")]), THRESHOLDS)

    assert decision.band is expected
    assert decision.band is not Band.LIKELY
    assert QualityFlag.LIMITED_DATA in decision.flags


# --- not enough data ----------------------------------------------------------


def test_no_comparison_is_not_enough_data() -> None:
    decision = assign_band(None, THRESHOLDS)

    assert decision.band is Band.NOT_ENOUGH_DATA
    assert decision.margin is None
    assert decision.margin_unit is None
    assert decision.flags == ()


def test_no_records_is_not_enough_data() -> None:
    assert band("180", []) is Band.NOT_ENOUGH_DATA


# --- earlier years and volatility ----------------------------------------------


def test_a_weak_earlier_year_blocks_likely() -> None:
    # 2024 is 10 points worse than the student, beyond the 2-point tolerance.
    records = [record(2025, "170"), record(2024, "190")]
    decision = assign_band(compare("180", records), THRESHOLDS)

    assert decision.band is Band.POSSIBLE


def test_an_earlier_year_exactly_at_the_tolerance_is_not_weak() -> None:
    records = [record(2025, "170"), record(2024, "182")]

    assert band("180", records) is Band.LIKELY


def test_max_earlier_weak_years_is_honoured() -> None:
    records = [
        record(2025, "170"),
        record(2024, "190"),
        record(2023, "185"),
    ]
    strict = assign_band(compare("180", records), THRESHOLDS)
    tolerant = assign_band(compare("180", records), replace(THRESHOLDS, max_earlier_weak_years=2))

    assert strict.band is Band.POSSIBLE
    assert tolerant.band is Band.LIKELY


def test_minimum_years_for_likely_is_honoured() -> None:
    records = [record(2025, "160"), record(2024, "150")]
    strict = replace(THRESHOLDS, minimum_years_for_likely=3)

    assert band("180", records) is Band.LIKELY
    assert assign_band(compare("180", records), strict).band is Band.POSSIBLE


# --- conflicting years --------------------------------------------------------


def test_conflicting_years_add_the_data_conflict_flag() -> None:
    records = [
        record(2025, "170", record_id="tit-2025-a"),
        record(2025, "180", record_id="tit-2025-b"),
        record(2024, "165"),
        record(2023, "160"),
    ]

    decision = assign_band(compare("180", records), THRESHOLDS)

    assert QualityFlag.DATA_CONFLICT in decision.flags
    # 2024 and 2023 remain: latest margin 15 -> Likely.
    assert decision.band is Band.LIKELY
    assert decision.margin == Decimal(15)


def test_only_conflicting_years_is_not_enough_data_with_the_flag() -> None:
    records = [
        record(2025, "170", record_id="tit-2025-a"),
        record(2025, "180", record_id="tit-2025-b"),
    ]

    decision = assign_band(compare("180", records), THRESHOLDS)

    assert decision.band is Band.NOT_ENOUGH_DATA
    assert decision.margin is None
    assert decision.flags == (QualityFlag.DATA_CONFLICT,)


def test_data_conflict_flag_comes_before_other_flags() -> None:
    records = [
        record(2025, "170", record_id="tit-2025-a"),
        record(2025, "180", record_id="tit-2025-b"),
        record(2024, "165"),
        record(2022, "100"),
    ]

    decision = assign_band(compare("180", records), THRESHOLDS)

    assert decision.flags == (QualityFlag.DATA_CONFLICT, QualityFlag.VOLATILE_YEARS)


def test_volatility_adds_a_flag_without_changing_the_band() -> None:
    stable = [record(2025, "170"), record(2024, "165")]
    volatile = [record(2025, "170"), record(2023, "140")]

    stable_decision = assign_band(compare("180", stable), THRESHOLDS)
    volatile_decision = assign_band(compare("180", volatile), THRESHOLDS)

    assert stable_decision.band is volatile_decision.band is Band.LIKELY
    assert QualityFlag.VOLATILE_YEARS not in stable_decision.flags
    assert QualityFlag.VOLATILE_YEARS in volatile_decision.flags


# --- thresholds validation ----------------------------------------------------


@pytest.mark.parametrize(
    "overrides",
    [
        {"likely_margin": Decimal(-1)},
        {"likely_earlier_tolerance": Decimal(-1)},
        {"possible_band": Decimal(-1)},
        {"volatility_threshold": Decimal(-1)},
        {"max_earlier_weak_years": -1},
        {"minimum_years_for_likely": 0},
        {"recency_weights": ()},
        {"recency_weights": (Decimal(-1),)},
        {"ambitious_limit": Decimal(1)},  # below possible_band
    ],
)
def test_invalid_thresholds_are_rejected(overrides: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        replace(THRESHOLDS, **overrides)  # type: ignore[arg-type]


# --- explanations -------------------------------------------------------------


def test_explanation_carries_the_decision_and_its_records() -> None:
    comparison = compare("180", GOLDEN_RECORDS)
    assert comparison is not None
    decision = assign_band(comparison, THRESHOLDS)

    explanation = build_explanation(decision, comparison)

    assert explanation.band is Band.LIKELY
    assert explanation.margin == Decimal(10)
    assert explanation.margin_unit is MarginUnit.POINTS
    assert explanation.records_used == comparison.records_used
    assert explanation.flags == ()
    assert explanation.rule_not_confirmed is False
    assert explanation.last_verified_at == VERIFIED


def test_explanation_adds_the_unconfirmed_rule_flag() -> None:
    comparison = compare("180", GOLDEN_RECORDS)
    decision = assign_band(comparison, THRESHOLDS)

    explanation = build_explanation(decision, comparison, rule_not_confirmed=True)

    assert explanation.rule_not_confirmed is True
    assert QualityFlag.RULE_NOT_CONFIRMED in explanation.flags


def test_explanation_last_verified_at_is_the_oldest_record_timestamp() -> None:
    older = datetime(2025, 1, 1, tzinfo=UTC)
    newer = datetime(2026, 1, 1, tzinfo=UTC)
    records = [
        ComparableRecord(
            record_id="tit-2025",
            year=2025,
            round_code="4",
            closing_value=Decimal("170"),
            source_url="https://test-institute.example.test/2025",
            verified_at=newer,
        ),
        ComparableRecord(
            record_id="tit-2024",
            year=2024,
            round_code="4",
            closing_value=Decimal("165"),
            source_url="https://test-institute.example.test/2024",
            verified_at=older,
        ),
    ]
    comparison = compare("180", records)
    decision = assign_band(comparison, THRESHOLDS)

    explanation = build_explanation(decision, comparison)

    assert explanation.last_verified_at == older


def test_explanation_without_comparison_has_no_records() -> None:
    decision = assign_band(None, THRESHOLDS)

    explanation = build_explanation(decision, None)

    assert explanation.band is Band.NOT_ENOUGH_DATA
    assert explanation.records_used == ()
    assert explanation.last_verified_at is None
