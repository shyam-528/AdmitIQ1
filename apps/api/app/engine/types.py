"""Shared value types for the deterministic matching and banding engine.

Everything here is plain, immutable data: the engine never touches the database
or the network. Numeric values are :class:`~decimal.Decimal` so comparisons are
exact and reproducible.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from types import MappingProxyType


def as_decimal(value: Decimal | int | float, *, field: str) -> Decimal:
    """Coerce a JSON-friendly number to an exact, finite Decimal.

    Integers are exact. Floats are converted through their shortest decimal
    representation (``Decimal(str(value))``) so a JSON ``0.6`` is exactly
    ``0.6`` and not the binary approximation. Booleans are rejected because
    ``True`` is an ``int`` in Python.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise ValueError(f"{field} must be a number, got {type(value).__name__}.")
    try:
        number = Decimal(str(value)) if not isinstance(value, Decimal) else value
    except InvalidOperation:
        raise ValueError(f"{field} must be a number, got {value!r}.") from None
    if not number.is_finite():
        raise ValueError(f"{field} must be finite, got {value!r}.")
    return number


class MetricDirection(StrEnum):
    """Which direction is better for a metric.

    Marks, scores and percentiles improve as they rise; ranks improve as they
    fall.
    """

    HIGHER_IS_BETTER = "higher_is_better"
    LOWER_IS_BETTER = "lower_is_better"


class MarginUnit(StrEnum):
    """The unit a comparison margin is expressed in."""

    POINTS = "points"
    PERCENT = "percent"


class Band(StrEnum):
    """The recommendation band for one comparable course."""

    LIKELY = "likely"
    POSSIBLE = "possible"
    AMBITIOUS = "ambitious"
    NOT_ENOUGH_DATA = "not_enough_data"
    HIDDEN = "hidden"


class QualityFlag(StrEnum):
    """Machine-readable data-quality warnings attached to a result."""

    DATA_CONFLICT = "data_conflict"
    LIMITED_DATA = "limited_data"
    VOLATILE_YEARS = "volatile_years"
    FEE_NOT_AVAILABLE = "fee_not_available"
    RULE_NOT_CONFIRMED = "rule_not_confirmed"
    COVERAGE_GAP = "coverage_gap"


@dataclass(frozen=True)
class ComparableRecord:
    """One verified closing value for a single year and counselling round.

    ``round_code`` is kept as text because systems number rounds differently;
    :func:`app.engine.rounds.round_sort_key` orders it (a trailing number
    numerically, unnumbered codes lexicographically afterwards).
    ``source_page`` is a page or table reference inside the source document,
    and ``verified_at`` is when the record was last verified.
    """

    record_id: str
    year: int
    round_code: str
    closing_value: Decimal
    source_url: str
    source_page: str | None = None
    verified_at: datetime | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.record_id, str) or not self.record_id.strip():
            raise ValueError("record_id must be a non-empty string.")
        if isinstance(self.year, bool) or not isinstance(self.year, int) or self.year <= 0:
            raise ValueError(f"year must be a positive integer, got {self.year!r}.")
        if not isinstance(self.round_code, str) or not self.round_code.strip():
            raise ValueError("round_code must be a non-empty string.")
        closing = as_decimal(self.closing_value, field="closing_value")
        if closing < 0:
            raise ValueError(f"closing_value must not be negative, got {closing}.")
        if not isinstance(self.source_url, str) or not self.source_url.strip():
            raise ValueError("source_url must be a non-empty string.")
        if self.source_page is not None and not isinstance(self.source_page, str):
            raise ValueError("source_page must be text or None.")
        object.__setattr__(self, "closing_value", closing)


@dataclass(frozen=True)
class ComparisonResult:
    """The outcome of comparing a student value with per-year closing values.

    ``years_used`` and ``records_used`` are ordered latest year first, and
    ``per_year_margins`` maps each year to its margin. ``reference_rounds``
    holds every record that was not the final-round comparator (earlier rounds
    and duplicate final-round entries); it is reference material only and never
    feeds the margins.

    ``conflicting_years`` lists, latest first, the years whose final-round
    records disagreed on the closing value. Such a year is ambiguous, so it is
    excluded from the margins and kept only in ``reference_rounds``. When every
    year conflicts, ``years_used`` is empty and the year-derived fields are
    ``None``; the result still exists so the conflict can be surfaced.
    """

    direction: MetricDirection
    per_year_margins: Mapping[int, Decimal]
    latest_margin: Decimal | None
    weighted_margin: Decimal | None
    years_used: tuple[int, ...]
    volatility: Decimal | None
    is_volatile: bool
    records_used: tuple[ComparableRecord, ...]
    reference_rounds: tuple[ComparableRecord, ...]
    conflicting_years: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "per_year_margins", MappingProxyType(dict(self.per_year_margins)))
        for year in self.conflicting_years:
            if isinstance(year, bool) or not isinstance(year, int) or year <= 0:
                raise ValueError(
                    f"conflicting_years entries must be positive integers, got {year!r}."
                )
        if len(set(self.conflicting_years)) != len(self.conflicting_years):
            raise ValueError("conflicting_years must not repeat a year.")
        if self.conflicting_years != tuple(sorted(self.conflicting_years, reverse=True)):
            raise ValueError("conflicting_years must be ordered latest year first.")
        overlap = sorted(set(self.conflicting_years) & set(self.years_used))
        if overlap:
            raise ValueError(f"year(s) {overlap} cannot be both used and conflicting.")
        if not self.years_used:
            if not self.conflicting_years:
                raise ValueError(
                    "ComparisonResult needs at least one year or a conflicting year; "
                    "use None when no data."
                )
            if self.records_used or self.per_year_margins:
                raise ValueError("A year-less ComparisonResult cannot hold records or margins.")
            if self.latest_margin is not None or self.weighted_margin is not None:
                raise ValueError("A year-less ComparisonResult cannot hold margins.")
            if self.volatility is not None or self.is_volatile:
                raise ValueError("A year-less ComparisonResult cannot hold volatility.")
            return
        if self.latest_margin is None or self.weighted_margin is None or self.volatility is None:
            raise ValueError("Margins and volatility are required when years_used is not empty.")
        if tuple(record.year for record in self.records_used) != self.years_used:
            raise ValueError("records_used must hold exactly one record per year, latest first.")
        missing = [year for year in self.years_used if year not in self.per_year_margins]
        if missing:
            raise ValueError(f"per_year_margins is missing year(s): {missing}.")
        if self.latest_margin != self.per_year_margins[self.years_used[0]]:
            raise ValueError("latest_margin must equal the margin of the latest year.")

    @property
    def margin_unit(self) -> MarginUnit:
        """Points for marks-like metrics, percent for ranks."""
        if self.direction is MetricDirection.LOWER_IS_BETTER:
            return MarginUnit.PERCENT
        return MarginUnit.POINTS

    @property
    def latest_year(self) -> int:
        if not self.years_used:
            raise ValueError("latest_year is undefined when no year is comparable.")
        return self.years_used[0]
