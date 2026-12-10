"""Compare a student value with historical closing values, year by year.

Only comparable records (same admission system, metric type, category, quota
and round family) are passed in; this module never decides comparability. It
picks one primary comparator per year - the final round - and never fills a
missing year: a year with no record is simply absent from the result.

A year whose final-round records disagree on the closing value is ambiguous,
not resolvable: the year is excluded from the margins and reported in
``conflicting_years`` instead of silently picking one record.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from decimal import Decimal

from app.engine.rounds import round_sort_key
from app.engine.types import ComparableRecord, ComparisonResult, MetricDirection, as_decimal

_HUNDRED = Decimal(100)


class ComparisonError(ValueError):
    """The records or parameters cannot be compared deterministically."""


def _recency_weights(
    recency_weights: Sequence[Decimal | int | float],
) -> tuple[Decimal, ...]:
    if isinstance(recency_weights, (str, bytes)) or not isinstance(recency_weights, Sequence):
        raise ComparisonError("recency_weights must be a sequence of numbers.")
    if not recency_weights:
        raise ComparisonError("recency_weights must contain at least one weight.")
    weights = tuple(
        as_decimal(weight, field=f"recency_weights[{index}]")
        for index, weight in enumerate(recency_weights)
    )
    if any(weight < 0 for weight in weights):
        raise ComparisonError("recency_weights must not be negative.")
    if sum(weights, Decimal(0)) <= 0:
        raise ComparisonError("recency_weights must have a positive sum.")
    return weights


def _margin(
    student_value: Decimal,
    closing_value: Decimal,
    direction: MetricDirection,
    *,
    year: int,
) -> Decimal:
    if direction is MetricDirection.HIGHER_IS_BETTER:
        return student_value - closing_value
    if closing_value <= 0:
        raise ComparisonError(
            f"Rank closing value for {year} must be positive to compute a percentage margin, "
            f"got {closing_value}."
        )
    return (closing_value - student_value) / closing_value * _HUNDRED


def compare_to_closing(
    student_value: Decimal | int | float,
    records: Iterable[ComparableRecord],
    direction: MetricDirection,
    recency_weights: Sequence[Decimal | int | float],
    volatility_threshold: Decimal | int | float,
) -> ComparisonResult | None:
    """Compare ``student_value`` with the final-round closing value per year.

    Margins are points for marks (``student - closing``) and percent for ranks
    (``(closing - student) / closing * 100``, positive when the student's rank
    is better). The weighted margin weights the latest year most, using
    ``recency_weights`` in latest-to-oldest order; when more years are present
    than weights, the oldest weight is reused so no year is silently dropped.

    The final round of a year is the record with the highest
    :func:`app.engine.rounds.round_sort_key`. If the final-round records of one
    year carry different closing values the year is a conflict: all of its
    records move to ``reference_rounds`` and the year is listed in
    ``conflicting_years``, never silently resolved by record id.

    Volatility is the spread of closing values - points for marks, percent of
    the highest closing for ranks - and is flagged only when it is strictly
    above ``volatility_threshold``. Returns ``None`` when there are no records.
    """
    student = as_decimal(student_value, field="student_value")
    if student < 0:
        raise ComparisonError(f"student_value must not be negative, got {student}.")
    weights = _recency_weights(recency_weights)
    threshold = as_decimal(volatility_threshold, field="volatility_threshold")
    if threshold < 0:
        raise ComparisonError(f"volatility_threshold must not be negative, got {threshold}.")

    grouped: dict[int, list[ComparableRecord]] = {}
    for record in records:
        grouped.setdefault(record.year, []).append(record)
    if not grouped:
        return None

    selected: list[ComparableRecord] = []
    reference: list[ComparableRecord] = []
    conflicting_years: list[int] = []
    for year_records in grouped.values():
        ranked = sorted(
            year_records,
            key=lambda record: (round_sort_key(record.round_code), record.record_id),
            reverse=True,
        )
        final_key = round_sort_key(ranked[0].round_code)
        finals = [record for record in ranked if round_sort_key(record.round_code) == final_key]
        if len({record.closing_value for record in finals}) > 1:
            conflicting_years.append(ranked[0].year)
            reference.extend(ranked)
            continue
        selected.append(ranked[0])
        reference.extend(ranked[1:])
    selected.sort(key=lambda record: record.year, reverse=True)
    conflicting_years.sort(reverse=True)

    years_used = tuple(record.year for record in selected)

    reference.sort(
        key=lambda record: (record.year, round_sort_key(record.round_code), record.record_id),
        reverse=True,
    )

    if not selected:
        return ComparisonResult(
            direction=direction,
            per_year_margins={},
            latest_margin=None,
            weighted_margin=None,
            years_used=(),
            volatility=None,
            is_volatile=False,
            records_used=(),
            reference_rounds=tuple(reference),
            conflicting_years=tuple(conflicting_years),
        )

    per_year_margins = {
        record.year: _margin(student, record.closing_value, direction, year=record.year)
        for record in selected
    }
    margins = [per_year_margins[year] for year in years_used]
    weights_used = [
        weights[index] if index < len(weights) else weights[-1] for index in range(len(years_used))
    ]
    total_weight = sum(weights_used, Decimal(0))
    weighted_margin = (
        sum(
            (margin * weight for margin, weight in zip(margins, weights_used, strict=True)),
            Decimal(0),
        )
        / total_weight
    )

    closings = [record.closing_value for record in selected]
    highest_closing = max(closings)
    if direction is MetricDirection.HIGHER_IS_BETTER:
        volatility = highest_closing - min(closings)
    else:
        volatility = (highest_closing - min(closings)) / highest_closing * _HUNDRED

    return ComparisonResult(
        direction=direction,
        per_year_margins=per_year_margins,
        latest_margin=margins[0],
        weighted_margin=weighted_margin,
        years_used=years_used,
        volatility=volatility,
        is_volatile=volatility > threshold,
        records_used=tuple(selected),
        reference_rounds=tuple(reference),
        conflicting_years=tuple(conflicting_years),
    )
