"""Deterministic banding: turn a comparison into Likely/Possible/Ambitious/Hidden.

The rules follow docs/METHODOLOGY.md. Every threshold comes from versioned
configuration - nothing here is hard-coded per admission system - and the
decision depends only on the comparison and those thresholds, so the same
inputs always give the same band.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from types import MappingProxyType

from app.engine.types import (
    Band,
    ComparisonResult,
    MarginUnit,
    QualityFlag,
    as_decimal,
)

#: Severity order of the assignable bands: 0 is best, higher is worse. The
#: order is used by property tests to prove a better student value never
#: yields a worse band. NOT_ENOUGH_DATA is not assignable from a comparison.
BAND_SEVERITY: Mapping[Band, int] = MappingProxyType(
    {
        Band.LIKELY: 0,
        Band.POSSIBLE: 1,
        Band.AMBITIOUS: 2,
        Band.HIDDEN: 3,
    }
)


@dataclass(frozen=True)
class BandingThresholds:
    """Versioned thresholds for one admission system and metric type.

    All margins are in the metric's own margin unit: points for marks, percent
    for ranks. ``likely_margin`` is how far the latest year must be better than
    the closing value for Likely; ``likely_earlier_tolerance`` is how far an
    earlier year may be worse without counting as a weak year, and
    ``max_earlier_weak_years`` caps how many weak years Likely tolerates.
    ``possible_band`` is the tolerated deficit for Possible and
    ``ambitious_limit`` the tolerated deficit before a course is hidden.
    ``recency_weights`` and ``volatility_threshold`` are consumed by
    :func:`app.engine.comparison.compare_to_closing`.
    """

    likely_margin: Decimal
    likely_earlier_tolerance: Decimal
    max_earlier_weak_years: int
    possible_band: Decimal
    ambitious_limit: Decimal
    recency_weights: tuple[Decimal, ...]
    volatility_threshold: Decimal
    minimum_years_for_likely: int

    def __post_init__(self) -> None:
        likely_margin = as_decimal(self.likely_margin, field="likely_margin")
        tolerance = as_decimal(self.likely_earlier_tolerance, field="likely_earlier_tolerance")
        possible_band = as_decimal(self.possible_band, field="possible_band")
        ambitious_limit = as_decimal(self.ambitious_limit, field="ambitious_limit")
        volatility_threshold = as_decimal(self.volatility_threshold, field="volatility_threshold")
        if likely_margin < 0:
            raise ValueError(f"likely_margin must not be negative, got {likely_margin}.")
        if tolerance < 0:
            raise ValueError(f"likely_earlier_tolerance must not be negative, got {tolerance}.")
        if possible_band < 0:
            raise ValueError(f"possible_band must not be negative, got {possible_band}.")
        if ambitious_limit < possible_band:
            raise ValueError(
                "ambitious_limit must be at least possible_band "
                f"(got {ambitious_limit} < {possible_band})."
            )
        if volatility_threshold < 0:
            raise ValueError(
                f"volatility_threshold must not be negative, got {volatility_threshold}."
            )

        weak_years = self.max_earlier_weak_years
        if isinstance(weak_years, bool) or not isinstance(weak_years, int) or weak_years < 0:
            raise ValueError(
                f"max_earlier_weak_years must be a non-negative integer, got {weak_years!r}."
            )
        minimum_years = self.minimum_years_for_likely
        if isinstance(minimum_years, bool) or not isinstance(minimum_years, int):
            raise ValueError(f"minimum_years_for_likely must be an integer, got {minimum_years!r}.")
        if minimum_years < 1:
            raise ValueError(f"minimum_years_for_likely must be at least 1, got {minimum_years}.")

        raw_weights = self.recency_weights
        if isinstance(raw_weights, (str, bytes)) or not isinstance(raw_weights, Sequence):
            raise ValueError("recency_weights must be a sequence of numbers.")
        if not raw_weights:
            raise ValueError("recency_weights must contain at least one weight.")
        weights = tuple(
            as_decimal(weight, field=f"recency_weights[{index}]")
            for index, weight in enumerate(raw_weights)
        )
        if any(weight < 0 for weight in weights):
            raise ValueError("recency_weights must not be negative.")
        if sum(weights, Decimal(0)) <= 0:
            raise ValueError("recency_weights must have a positive sum.")

        object.__setattr__(self, "likely_margin", likely_margin)
        object.__setattr__(self, "likely_earlier_tolerance", tolerance)
        object.__setattr__(self, "possible_band", possible_band)
        object.__setattr__(self, "ambitious_limit", ambitious_limit)
        object.__setattr__(self, "volatility_threshold", volatility_threshold)
        object.__setattr__(self, "recency_weights", weights)


@dataclass(frozen=True)
class BandDecision:
    """A band plus the margin it was decided from and any quality flags."""

    band: Band
    margin: Decimal | None
    margin_unit: MarginUnit | None
    flags: tuple[QualityFlag, ...]


def assign_band(
    comparison: ComparisonResult | None,
    thresholds: BandingThresholds,
) -> BandDecision:
    """Assign a band to a comparison.

    - No comparison or no comparable year: ``not_enough_data``.
    - One year: never Likely. Possible within ``possible_band``, Ambitious
      within ``ambitious_limit``, otherwise Hidden - always with the
      ``limited_data`` flag.
    - Two or more years: Likely when the latest margin is at least
      ``likely_margin``, at least ``minimum_years_for_likely`` years are used
      and no more than ``max_earlier_weak_years`` earlier years are worse than
      ``-likely_earlier_tolerance``. Otherwise Possible within
      ``possible_band``, Ambitious within ``ambitious_limit``, else Hidden.

    A volatile comparison keeps its band but gains the ``volatile_years`` flag.
    A comparison with conflicting years gains the ``data_conflict`` flag and is
    banded from the remaining years only; if no year remains it is
    ``not_enough_data`` with that flag.
    """
    if comparison is None:
        return BandDecision(
            band=Band.NOT_ENOUGH_DATA,
            margin=None,
            margin_unit=None,
            flags=(),
        )

    conflict_flags: tuple[QualityFlag, ...] = (
        (QualityFlag.DATA_CONFLICT,) if comparison.conflicting_years else ()
    )
    if not comparison.years_used:
        return BandDecision(
            band=Band.NOT_ENOUGH_DATA,
            margin=None,
            margin_unit=None,
            flags=conflict_flags,
        )

    flags: list[QualityFlag] = list(conflict_flags)
    if comparison.is_volatile:
        flags.append(QualityFlag.VOLATILE_YEARS)

    years = comparison.years_used
    # Equal to latest_margin by ComparisonResult's invariant, but typed Decimal.
    latest = comparison.per_year_margins[years[0]]
    if len(years) == 1:
        flags.append(QualityFlag.LIMITED_DATA)
        if latest >= -thresholds.possible_band:
            band = Band.POSSIBLE
        elif latest >= -thresholds.ambitious_limit:
            band = Band.AMBITIOUS
        else:
            band = Band.HIDDEN
    else:
        earlier_margins = [comparison.per_year_margins[year] for year in years[1:]]
        weak_years = sum(
            1 for margin in earlier_margins if margin < -thresholds.likely_earlier_tolerance
        )
        if (
            len(years) >= thresholds.minimum_years_for_likely
            and latest >= thresholds.likely_margin
            and weak_years <= thresholds.max_earlier_weak_years
        ):
            band = Band.LIKELY
        elif latest >= -thresholds.possible_band:
            band = Band.POSSIBLE
        elif latest >= -thresholds.ambitious_limit:
            band = Band.AMBITIOUS
        else:
            band = Band.HIDDEN

    return BandDecision(
        band=band,
        margin=latest,
        margin_unit=comparison.margin_unit,
        flags=tuple(flags),
    )
