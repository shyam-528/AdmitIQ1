"""Deterministic TNEA cutoff calculation.

The calculator is pure: the official formula is passed in as parsed rule data
and every computation uses exact Decimal arithmetic. The stored cutoff is
never rounded; rounding exists only in :func:`format_cutoff` for display.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from types import MappingProxyType

from app.domain.tnea.rules import SUBJECTS, CutoffFormula


class InvalidMarksError(ValueError):
    """Subject marks are outside the range the rule allows.

    ``fields`` lists every offending subject in mathematics, physics,
    chemistry order and ``problems`` explains each one. Marks are never
    clamped.
    """

    def __init__(self, problems: Mapping[str, str]) -> None:
        self.problems: Mapping[str, str] = MappingProxyType(dict(problems))
        self.fields: tuple[str, ...] = tuple(problems)
        details = "; ".join(f"{field}: {reason}" for field, reason in problems.items())
        super().__init__(f"Invalid subject marks ({details}).")


def _coerce_mark(value: object, *, field: str) -> Decimal:
    """Accept Decimal or int (exact); reject booleans, floats and other types."""
    if isinstance(value, bool):
        raise TypeError(f"{field} must be a number, not a boolean.")
    if isinstance(value, int):
        mark = Decimal(value)
    elif isinstance(value, Decimal):
        mark = value
    else:
        raise TypeError(
            f"{field} must be a Decimal or int for exact arithmetic, got {type(value).__name__}."
        )
    if not mark.is_finite():
        raise ValueError(f"{field} must be a finite number, got {mark}.")
    return mark


@dataclass(frozen=True)
class SubjectMarks:
    """TNEA subject marks: mathematics, physics and chemistry."""

    mathematics: Decimal
    physics: Decimal
    chemistry: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "mathematics", _coerce_mark(self.mathematics, field="mathematics"))
        object.__setattr__(self, "physics", _coerce_mark(self.physics, field="physics"))
        object.__setattr__(self, "chemistry", _coerce_mark(self.chemistry, field="chemistry"))

    def as_mapping(self) -> Mapping[str, Decimal]:
        """Marks keyed by subject name, in the canonical subject order."""
        return MappingProxyType(
            {
                "mathematics": self.mathematics,
                "physics": self.physics,
                "chemistry": self.chemistry,
            }
        )


@dataclass(frozen=True)
class CutoffResult:
    """An exact TNEA cutoff with the rule metadata behind it.

    ``value`` is never rounded. ``published_decimals`` is how many decimals the
    official aggregate publishes, and ``exact_cutoff_supported`` is false when
    the marks were not normalised marks (the brochure formula only applies to
    normalised marks).
    """

    value: Decimal
    maximum: Decimal
    components: Mapping[str, Decimal]
    rounding_confirmed: bool
    published_decimals: int
    exact_cutoff_supported: bool

    def __post_init__(self) -> None:
        object.__setattr__(self, "components", MappingProxyType(dict(self.components)))
        decimals = self.published_decimals
        if isinstance(decimals, bool) or not isinstance(decimals, int) or decimals < 0:
            raise ValueError("published_decimals must be a non-negative integer.")


def calculate_cutoff(
    marks: SubjectMarks,
    formula: CutoffFormula,
    *,
    marks_are_normalised: bool = True,
) -> CutoffResult:
    """Apply the official TNEA reduction to already-normalised subject marks.

    Each subject mark is multiplied by its weight from the versioned rule
    (mathematics at full weight, physics and chemistry at half weight in the
    official 2025/2026 formula) and summed with exact Decimal arithmetic. No
    value is rounded and no mark is clamped.

    ``marks_are_normalised`` defaults to true because the brochure formula
    applies to marks normalised to the Tamil Nadu State Board pattern. Passing
    false marks the result ``exact_cutoff_supported = False``; this function
    never normalises marks itself.
    """
    subject_marks = marks.as_mapping()
    limit = formula.normalised_subject_max
    problems: dict[str, str] = {}
    for subject in SUBJECTS:
        mark = subject_marks[subject]
        if mark < 0:
            problems[subject] = f"must not be negative (got {mark})"
        elif mark > limit:
            problems[subject] = f"must be at most {limit} (got {mark})"
    if problems:
        raise InvalidMarksError(problems)

    weights = formula.weights
    components = {subject: subject_marks[subject] * weights[subject] for subject in SUBJECTS}
    return CutoffResult(
        value=sum(components.values(), Decimal(0)),
        maximum=formula.maximum_total,
        components=components,
        rounding_confirmed=formula.rounding_confirmed,
        published_decimals=formula.published_aggregate_decimals,
        exact_cutoff_supported=marks_are_normalised,
    )


def format_cutoff(result: CutoffResult) -> str:
    """Format a cutoff for display only, with the published number of decimals.

    This never changes ``result.value`` and must not feed comparisons or
    eligibility decisions. Because the official rounding rule is not
    confirmed, the display rounds half up.
    """
    quantum = Decimal(1).scaleb(-result.published_decimals)
    return format(result.value.quantize(quantum, rounding=ROUND_HALF_UP), "f")
