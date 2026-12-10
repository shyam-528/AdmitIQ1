"""Deterministic TNEA minimum-eligibility check.

The PCM average is compared with the stored category minimum exactly; no
rounding is applied because the official note says rounding of marks and
normalised marks is not considered for minimum eligibility.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app.domain.tnea.calculator import InvalidMarksError, SubjectMarks
from app.domain.tnea.rules import MinimumEligibility

_THREE = Decimal(3)


def _display(value: Decimal) -> str:
    """Render a Decimal for a message without rounding it."""
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


@dataclass(frozen=True)
class EligibilityResult:
    """The minimum-eligibility outcome for one candidate and category.

    ``requires_tamil_nadu_native`` exposes TNEA's nativity requirement for the
    caller to check separately. The official nativity rule is unconfirmed and
    is never hard-failed here: this result only covers the PCM minimum.
    ``required_minimum`` is None when the category code has no stored rule.
    """

    eligible: bool
    pcm_average: Decimal
    required_minimum: Decimal | None
    reason: str
    requires_tamil_nadu_native: bool


def check_eligibility(
    marks: SubjectMarks,
    category_code: str,
    minimums: MinimumEligibility,
) -> EligibilityResult:
    """Check the PCM average against the stored minimum for ``category_code``.

    The decision compares the exact PCM total with three times the minimum
    (``total / 3 >= minimum`` without ever rounding the division). An unknown
    category is not eligible and never inherits another category's minimum.
    """
    subject_marks = marks.as_mapping()
    problems = {
        subject: f"must not be negative (got {mark})"
        for subject, mark in subject_marks.items()
        if mark < 0
    }
    if problems:
        raise InvalidMarksError(problems)

    total = sum(subject_marks.values(), Decimal(0))
    pcm_average = total / _THREE
    required = minimums.minimum_for(category_code)
    # TNEA requires nativity eligibility, but the official rule is not loaded
    # and cannot be evaluated from marks, so it is exposed, never hard-failed.
    requires_tamil_nadu_native = True

    if required is None:
        return EligibilityResult(
            eligible=False,
            pcm_average=pcm_average,
            required_minimum=None,
            reason=(
                f"Unknown category {category_code!r}: no minimum eligibility rule is "
                "stored for it, so eligibility is not assumed."
            ),
            requires_tamil_nadu_native=requires_tamil_nadu_native,
        )

    eligible = total >= required * _THREE
    if eligible:
        reason = (
            f"PCM average {_display(pcm_average)} meets the {category_code} minimum "
            f"of {_display(required)}."
        )
    else:
        reason = (
            f"PCM average {_display(pcm_average)} is below the {category_code} minimum "
            f"of {_display(required)}."
        )
    return EligibilityResult(
        eligible=eligible,
        pcm_average=pcm_average,
        required_minimum=required,
        reason=reason,
        requires_tamil_nadu_native=requires_tamil_nadu_native,
    )
