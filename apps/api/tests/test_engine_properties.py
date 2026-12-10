"""Property tests for the engine: monotonicity, determinism and band ordering.

Invariants are checked with Hypothesis over generated record sets and student
values, so they hold for arbitrary inputs - not only the hand-picked grid the
golden tests cover. Everything is synthetic: the Test Institute of Technology
and invented closing values.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from app.engine.banding import BAND_SEVERITY, assign_band
from app.engine.comparison import compare_to_closing
from app.engine.config import banding_for
from app.engine.rounds import round_sort_key
from app.engine.types import Band, ComparableRecord, ComparisonResult, MetricDirection

VERIFIED = datetime(2026, 6, 1, tzinfo=UTC)
THRESHOLDS = banding_for("TNEA", "TNEA_CUTOFF_MARK").thresholds
MARKS = MetricDirection.HIGHER_IS_BETTER
RANKS = MetricDirection.LOWER_IS_BETTER

#: Small, fast profile: a handful of examples keeps the suite quick.
FAST = settings(max_examples=50, deadline=None)

YEARS = st.integers(min_value=2020, max_value=2025)
ROUND_CODES = st.sampled_from(["1", "2", "3", "4", "ROUND_2", "ROUND_10"])
CLOSINGS = st.integers(min_value=1, max_value=200).map(lambda value: Decimal(value))
STUDENTS = st.integers(min_value=0, max_value=200).map(lambda value: Decimal(value))


@st.composite
def record_sets(draw: st.DrawFn) -> list[ComparableRecord]:
    """One record for distinct years, so no year conflicts by accident."""
    years = draw(st.lists(YEARS, min_size=1, max_size=3, unique=True))
    return [
        ComparableRecord(
            record_id=f"tit-{year}",
            year=year,
            round_code=draw(ROUND_CODES),
            closing_value=draw(CLOSINGS),
            source_url=f"https://test-institute.example.test/cutoffs/{year}",
            source_page="Table 4",
            verified_at=VERIFIED,
        )
        for year in years
    ]


def compare(
    student: Decimal,
    records: list[ComparableRecord],
    direction: MetricDirection,
) -> ComparisonResult | None:
    return compare_to_closing(
        student,
        records,
        direction,
        THRESHOLDS.recency_weights,
        THRESHOLDS.volatility_threshold,
    )


def severity(band: Band) -> int:
    return BAND_SEVERITY[band]


def test_band_ordering_is_stable() -> None:
    assert set(BAND_SEVERITY) == {Band.LIKELY, Band.POSSIBLE, Band.AMBITIOUS, Band.HIDDEN}
    assert (
        BAND_SEVERITY[Band.LIKELY]
        < BAND_SEVERITY[Band.POSSIBLE]
        < BAND_SEVERITY[Band.AMBITIOUS]
        < BAND_SEVERITY[Band.HIDDEN]
    )
    assert Band.NOT_ENOUGH_DATA not in BAND_SEVERITY


@FAST
@given(records=record_sets(), student=STUDENTS, step=st.integers(min_value=0, max_value=50))
def test_higher_marks_never_give_a_worse_band(
    records: list[ComparableRecord], student: Decimal, step: int
) -> None:
    lower = assign_band(compare(student, records, MARKS), THRESHOLDS).band
    higher = assign_band(compare(student + step, records, MARKS), THRESHOLDS).band

    assert severity(higher) <= severity(lower)


@FAST
@given(
    records=record_sets(),
    student=st.integers(min_value=1, max_value=200).map(lambda value: Decimal(value)),
    step=st.integers(min_value=0, max_value=50),
)
def test_lower_better_rank_never_gives_a_worse_band(
    records: list[ComparableRecord], student: Decimal, step: int
) -> None:
    # A higher rank number is a worse rank.
    worse_rank = assign_band(compare(student + step, records, RANKS), THRESHOLDS).band
    better_rank = assign_band(compare(student, records, RANKS), THRESHOLDS).band

    assert severity(better_rank) <= severity(worse_rank)


@FAST
@given(records=record_sets(), student=STUDENTS)
def test_latest_margin_is_monotone_in_marks(
    records: list[ComparableRecord], student: Decimal
) -> None:
    current = compare(student, records, MARKS)
    improved = compare(student + 1, records, MARKS)

    assert current is not None and improved is not None
    assert current.latest_margin is not None and improved.latest_margin is not None
    assert improved.latest_margin >= current.latest_margin


@FAST
@given(
    records=record_sets(),
    student=st.integers(min_value=1, max_value=200).map(lambda value: Decimal(value)),
)
def test_latest_margin_is_monotone_in_ranks(
    records: list[ComparableRecord], student: Decimal
) -> None:
    current = compare(student, records, RANKS)
    improved = compare(student - 1, records, RANKS)

    assert current is not None and improved is not None
    assert current.latest_margin is not None and improved.latest_margin is not None
    assert improved.latest_margin >= current.latest_margin


@FAST
@given(records=record_sets(), student=STUDENTS, direction=st.sampled_from([MARKS, RANKS]))
def test_same_inputs_give_the_same_output(
    records: list[ComparableRecord], student: Decimal, direction: MetricDirection
) -> None:
    first = compare(student, records, direction)
    second = compare(student, records, direction)

    assert first == second
    assert assign_band(first, THRESHOLDS) == assign_band(second, THRESHOLDS)


@FAST
@given(records=record_sets(), student=STUDENTS, direction=st.sampled_from([MARKS, RANKS]))
def test_input_order_never_changes_the_output(
    records: list[ComparableRecord], student: Decimal, direction: MetricDirection
) -> None:
    forward = compare(student, records, direction)
    reversed_input = compare(student, list(reversed(records)), direction)

    assert forward == reversed_input


@FAST
@given(records=record_sets(), student=STUDENTS)
def test_weighted_margin_stays_between_the_year_margins(
    records: list[ComparableRecord], student: Decimal
) -> None:
    comparison = compare(student, records, MARKS)

    assert comparison is not None
    assert comparison.weighted_margin is not None
    margins = comparison.per_year_margins.values()
    assert min(margins) <= comparison.weighted_margin <= max(margins)


@FAST
@given(
    prefix=st.text(alphabet="ROUND_ abc", max_size=8),
    lower=st.integers(min_value=0, max_value=98),
    step=st.integers(min_value=1, max_value=99),
)
def test_a_higher_trailing_number_sorts_later(prefix: str, lower: int, step: int) -> None:
    assert round_sort_key(f"{prefix}{lower}") < round_sort_key(f"{prefix}{lower + step}")


@FAST
@given(round_code=st.text(alphabet="0123456789ROUND_ abc", min_size=1, max_size=12))
def test_round_sort_key_is_deterministic(round_code: str) -> None:
    assert round_sort_key(round_code) == round_sort_key(round_code)


def test_unnumbered_codes_sort_after_numbered_ones() -> None:
    assert round_sort_key("special") > round_sort_key("9999")


def test_round_sort_key_orders_round_10_after_round_2() -> None:
    codes = ["1", "2", "9", "10", "ROUND_2", "ROUND_10", "special"]
    ordered = sorted(codes, key=round_sort_key)

    # The numeric suffix decides first; the text breaks ties ("2" < "ROUND_2").
    assert ordered == ["1", "2", "ROUND_2", "9", "10", "ROUND_10", "special"]
