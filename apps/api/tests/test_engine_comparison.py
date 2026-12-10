"""Unit tests for the deterministic year-by-year comparison engine."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from app.engine.comparison import ComparisonError, compare_to_closing
from app.engine.types import ComparableRecord, MarginUnit, MetricDirection

VERIFIED = datetime(2026, 6, 1, tzinfo=UTC)
WEIGHTS = (Decimal("1.0"), Decimal("0.6"), Decimal("0.3"))
THRESHOLD = Decimal(10)
MARKS = MetricDirection.HIGHER_IS_BETTER
RANKS = MetricDirection.LOWER_IS_BETTER


def record(
    record_id: str,
    year: int,
    round_code: str,
    closing: str,
    *,
    page: str | None = "Table 4",
) -> ComparableRecord:
    """A clearly synthetic comparable record from the Test Institute of Technology."""
    return ComparableRecord(
        record_id=record_id,
        year=year,
        round_code=round_code,
        closing_value=Decimal(closing),
        source_url=f"https://test-institute.example.test/cutoffs/{year}",
        source_page=page,
        verified_at=VERIFIED,
    )


# --- final round selection ---------------------------------------------------


def test_final_round_is_the_primary_comparator() -> None:
    result = compare_to_closing(
        Decimal(180),
        [
            record("tit-2025-r1", 2025, "1", "150"),
            record("tit-2025-r2", 2025, "2", "160"),
            record("tit-2025-r3", 2025, "3", "170"),
        ],
        MARKS,
        WEIGHTS,
        THRESHOLD,
    )

    assert result is not None
    assert result.years_used == (2025,)
    assert result.latest_margin == Decimal(10)
    assert [entry.round_code for entry in result.reference_rounds] == ["2", "1"]
    assert [entry.round_code for entry in result.records_used] == ["3"]


def test_reference_rounds_do_not_change_the_primary_comparison() -> None:
    finals = [record("tit-2025-r4", 2025, "4", "170"), record("tit-2024-r4", 2024, "4", "160")]
    with_earlier = [
        *finals,
        record("tit-2025-r1", 2025, "1", "120"),
        record("tit-2024-r2", 2024, "2", "190"),
    ]

    plain = compare_to_closing(Decimal(180), finals, MARKS, WEIGHTS, THRESHOLD)
    extended = compare_to_closing(Decimal(180), with_earlier, MARKS, WEIGHTS, THRESHOLD)

    assert plain is not None and extended is not None
    assert extended.per_year_margins == plain.per_year_margins
    assert extended.latest_margin == plain.latest_margin
    assert extended.weighted_margin == plain.weighted_margin
    assert extended.volatility == plain.volatility
    assert extended.years_used == plain.years_used
    assert extended.reference_rounds != plain.reference_rounds


def test_round_codes_are_ordered_numerically() -> None:
    result = compare_to_closing(
        Decimal(180),
        [record("tit-2025-r9", 2025, "9", "150"), record("tit-2025-r10", 2025, "10", "170")],
        MARKS,
        WEIGHTS,
        THRESHOLD,
    )

    assert result is not None
    assert result.records_used[0].record_id == "tit-2025-r10"
    assert result.latest_margin == Decimal(10)


def test_round_10_is_later_than_round_2() -> None:
    result = compare_to_closing(
        Decimal(180),
        [
            record("tit-2025-r2", 2025, "ROUND_2", "150"),
            record("tit-2025-r10", 2025, "ROUND_10", "170"),
        ],
        MARKS,
        WEIGHTS,
        THRESHOLD,
    )

    assert result is not None
    assert result.records_used[0].record_id == "tit-2025-r10"
    assert result.latest_margin == Decimal(10)


def test_duplicate_final_round_with_equal_closing_is_deterministic() -> None:
    records = [
        record("tit-a", 2025, "4", "170"),
        record("tit-b", 2025, "4", "170"),
    ]

    forward = compare_to_closing(Decimal(180), records, MARKS, WEIGHTS, THRESHOLD)
    reversed_input = compare_to_closing(
        Decimal(180), list(reversed(records)), MARKS, WEIGHTS, THRESHOLD
    )

    assert forward is not None and reversed_input is not None
    assert forward == reversed_input
    assert forward.conflicting_years == ()
    assert forward.records_used[0].record_id == "tit-b"
    assert [entry.record_id for entry in forward.reference_rounds] == ["tit-a"]


# --- conflicting final-round records ------------------------------------------


def test_conflicting_final_round_records_exclude_the_year() -> None:
    records = [
        record("tit-a", 2025, "4", "170"),
        record("tit-b", 2025, "4", "180"),
    ]

    forward = compare_to_closing(Decimal(180), records, MARKS, WEIGHTS, THRESHOLD)
    reversed_input = compare_to_closing(
        Decimal(180), list(reversed(records)), MARKS, WEIGHTS, THRESHOLD
    )

    assert forward is not None and reversed_input is not None
    assert forward == reversed_input
    assert forward.conflicting_years == (2025,)
    assert forward.years_used == ()
    assert forward.records_used == ()
    assert forward.per_year_margins == {}
    assert forward.latest_margin is None
    assert forward.weighted_margin is None
    assert forward.volatility is None
    assert forward.is_volatile is False
    assert [entry.record_id for entry in forward.reference_rounds] == ["tit-b", "tit-a"]


def test_conflicting_year_is_excluded_but_other_years_are_used() -> None:
    records = [
        record("tit-2025-a", 2025, "4", "170"),
        record("tit-2025-b", 2025, "4", "180"),
        record("tit-2024", 2024, "4", "160"),
        record("tit-2023", 2023, "4", "150"),
    ]

    result = compare_to_closing(Decimal(180), records, MARKS, WEIGHTS, THRESHOLD)

    assert result is not None
    assert result.conflicting_years == (2025,)
    assert result.years_used == (2024, 2023)
    assert result.per_year_margins == {2024: Decimal(20), 2023: Decimal(30)}
    assert result.latest_margin == Decimal(20)
    assert result.weighted_margin == (Decimal(20) + Decimal(30) * Decimal("0.6")) / Decimal("1.6")
    assert result.volatility == Decimal(10)
    assert {entry.year for entry in result.reference_rounds} == {2025}


def test_conflicting_earlier_year_does_not_affect_the_latest() -> None:
    records = [
        record("tit-2025", 2025, "4", "170"),
        record("tit-2023-a", 2023, "4", "150"),
        record("tit-2023-b", 2023, "4", "140"),
    ]

    result = compare_to_closing(Decimal(180), records, MARKS, WEIGHTS, THRESHOLD)

    assert result is not None
    assert result.conflicting_years == (2023,)
    assert result.years_used == (2025,)
    assert result.latest_margin == Decimal(10)


def test_conflicting_years_are_ordered_latest_first() -> None:
    records = [
        record("tit-2023-a", 2023, "4", "150"),
        record("tit-2023-b", 2023, "4", "140"),
        record("tit-2025-a", 2025, "4", "170"),
        record("tit-2025-b", 2025, "4", "180"),
    ]

    result = compare_to_closing(Decimal(180), records, MARKS, WEIGHTS, THRESHOLD)

    assert result is not None
    assert result.conflicting_years == (2025, 2023)


# --- margins -----------------------------------------------------------------


def test_marks_margins_are_points() -> None:
    result = compare_to_closing(
        Decimal(180),
        [record("tit-2025", 2025, "4", "170"), record("tit-2024", 2024, "4", "160")],
        MARKS,
        WEIGHTS,
        THRESHOLD,
    )

    assert result is not None
    assert result.per_year_margins == {2025: Decimal(10), 2024: Decimal(20)}
    assert result.latest_margin == Decimal(10)
    assert result.margin_unit is MarginUnit.POINTS
    assert result.latest_year == 2025


def test_rank_margins_are_percent_and_positive_when_better() -> None:
    result = compare_to_closing(
        Decimal(1000),
        [record("tit-2025", 2025, "4", "2000"), record("tit-2024", 2024, "4", "500")],
        RANKS,
        WEIGHTS,
        THRESHOLD,
    )

    assert result is not None
    assert result.per_year_margins[2025] == Decimal(50)
    assert result.per_year_margins[2024] == Decimal(-100)
    assert result.latest_margin == Decimal(50)
    assert result.margin_unit is MarginUnit.PERCENT


def test_golden_three_year_fixture() -> None:
    """Test Institute of Technology, TNEA cutoff marks, final rounds only.

    2025 closing 170 -> margin 10; 2024 closing 165 -> margin 15; 2023
    closing 160 -> margin 20. Weighted: (10*1.0 + 15*0.6 + 20*0.3) / 1.9
    = 25 / 1.9. Volatility: 170 - 160 = 10 points (not above the threshold).
    """
    records = [
        record("tit-2025", 2025, "4", "170"),
        record("tit-2024", 2024, "4", "165"),
        record("tit-2023", 2023, "4", "160"),
    ]

    result = compare_to_closing(Decimal(180), records, MARKS, WEIGHTS, THRESHOLD)

    assert result is not None
    assert result.years_used == (2025, 2024, 2023)
    assert result.per_year_margins == {2025: Decimal(10), 2024: Decimal(15), 2023: Decimal(20)}
    assert result.latest_margin == Decimal(10)
    assert result.weighted_margin == Decimal(25) / Decimal("1.9")
    assert result.volatility == Decimal(10)
    assert result.is_volatile is False


def test_recency_weights_apply_latest_year_first() -> None:
    # margins 10 (2025) and 20 (2024): (10*1.0 + 20*0.6) / 1.6 = 13.75.
    result = compare_to_closing(
        Decimal(180),
        [record("tit-2025", 2025, "4", "170"), record("tit-2024", 2024, "4", "160")],
        MARKS,
        (Decimal("1.0"), Decimal("0.6")),
        THRESHOLD,
    )

    assert result is not None
    assert result.weighted_margin == Decimal("13.75")


def test_extra_years_reuse_the_oldest_weight() -> None:
    result = compare_to_closing(
        Decimal(190),
        [
            record("tit-2025", 2025, "4", "180"),
            record("tit-2024", 2024, "4", "170"),
            record("tit-2023", 2023, "4", "160"),
        ],
        MARKS,
        (Decimal("1"), Decimal("0.5")),
        THRESHOLD,
    )

    assert result is not None
    # margins 10, 20, 30 with weights 1, 0.5, 0.5 -> (10 + 10 + 15) / 2 = 17.5.
    assert result.weighted_margin == Decimal("17.5")


def test_weighted_margin_is_between_the_lowest_and_highest_margin() -> None:
    result = compare_to_closing(
        Decimal(180),
        [
            record("tit-2025", 2025, "4", "170"),
            record("tit-2024", 2024, "4", "185"),
            record("tit-2023", 2023, "4", "160"),
        ],
        MARKS,
        WEIGHTS,
        THRESHOLD,
    )

    assert result is not None
    assert result.weighted_margin is not None
    assert Decimal(-5) <= result.weighted_margin <= Decimal(20)


def test_missing_years_are_never_interpolated() -> None:
    result = compare_to_closing(
        Decimal(180),
        [record("tit-2025", 2025, "4", "170"), record("tit-2023", 2023, "4", "160")],
        MARKS,
        WEIGHTS,
        THRESHOLD,
    )

    assert result is not None
    assert result.years_used == (2025, 2023)
    assert 2024 not in result.per_year_margins


def test_no_records_returns_none() -> None:
    assert compare_to_closing(Decimal(180), [], MARKS, WEIGHTS, THRESHOLD) is None


# --- volatility --------------------------------------------------------------


def test_marks_volatility_is_the_spread_in_points() -> None:
    result = compare_to_closing(
        Decimal(180),
        [
            record("tit-2025", 2025, "4", "170"),
            record("tit-2024", 2024, "4", "150"),
            record("tit-2023", 2023, "4", "160"),
        ],
        MARKS,
        WEIGHTS,
        THRESHOLD,
    )

    assert result is not None
    assert result.volatility == Decimal(20)
    assert result.is_volatile is True


def test_rank_volatility_is_percent_of_the_highest_closing() -> None:
    result = compare_to_closing(
        Decimal(1000),
        [record("tit-2025", 2025, "4", "2000"), record("tit-2024", 2024, "4", "1000")],
        RANKS,
        WEIGHTS,
        THRESHOLD,
    )

    assert result is not None
    assert result.volatility == Decimal(50)
    assert result.is_volatile is True


def test_volatility_at_the_threshold_is_not_flagged() -> None:
    result = compare_to_closing(
        Decimal(180),
        [record("tit-2025", 2025, "4", "170"), record("tit-2024", 2024, "4", "160")],
        MARKS,
        WEIGHTS,
        Decimal(10),
    )

    assert result is not None
    assert result.volatility == Decimal(10)
    assert result.is_volatile is False


def test_single_year_is_never_volatile() -> None:
    result = compare_to_closing(
        Decimal(180), [record("tit-2025", 2025, "4", "100")], MARKS, WEIGHTS, Decimal(0)
    )

    assert result is not None
    assert result.volatility == Decimal(0)
    assert result.is_volatile is False


# --- validation --------------------------------------------------------------


def test_zero_rank_closing_is_rejected() -> None:
    with pytest.raises(ComparisonError, match="positive"):
        compare_to_closing(
            Decimal(1000), [record("tit-2025", 2025, "4", "0")], RANKS, WEIGHTS, THRESHOLD
        )


def test_zero_marks_closing_is_allowed() -> None:
    result = compare_to_closing(
        Decimal(180), [record("tit-2025", 2025, "4", "0")], MARKS, WEIGHTS, THRESHOLD
    )

    assert result is not None
    assert result.latest_margin == Decimal(180)


def test_negative_student_value_is_rejected() -> None:
    with pytest.raises(ComparisonError, match="negative"):
        compare_to_closing(Decimal(-1), [record("tit-2025", 2025, "4", "170")], MARKS, WEIGHTS, 10)


def test_negative_closing_value_is_rejected_at_record_creation() -> None:
    with pytest.raises(ValueError, match="negative"):
        record("tit-2025", 2025, "4", "-1")


@pytest.mark.parametrize(
    "weights",
    [(), (Decimal("-1"),), (Decimal(0), Decimal(0))],
)
def test_invalid_weights_are_rejected(weights: tuple[Decimal, ...]) -> None:
    with pytest.raises(ComparisonError):
        compare_to_closing(
            Decimal(180), [record("tit-2025", 2025, "4", "170")], MARKS, weights, THRESHOLD
        )


def test_negative_volatility_threshold_is_rejected() -> None:
    with pytest.raises(ComparisonError, match="volatility_threshold"):
        compare_to_closing(
            Decimal(180), [record("tit-2025", 2025, "4", "170")], MARKS, WEIGHTS, Decimal(-1)
        )


def test_same_inputs_give_the_same_result() -> None:
    records = [record("tit-2025", 2025, "4", "170"), record("tit-2024", 2024, "4", "165")]

    first = compare_to_closing(Decimal(180), records, MARKS, WEIGHTS, THRESHOLD)
    second = compare_to_closing(Decimal(180), records, MARKS, WEIGHTS, THRESHOLD)

    assert first == second
