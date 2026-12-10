"""Versioned TNEA rule data parsed from stored ``rule_value`` JSON.

These parsers only validate and expose official rule data; they never fill in
missing values. A malformed rule value raises :class:`TneaRuleError` instead of
falling back to a default, so an unconfirmed rule can never silently become a
hard-coded assumption.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from types import MappingProxyType
from typing import Any

SUBJECTS: tuple[str, ...] = ("mathematics", "physics", "chemistry")


class TneaRuleError(ValueError):
    """Stored TNEA rule data is missing, malformed or internally inconsistent."""


def _as_decimal(value: Any, *, field: str) -> Decimal:
    """Convert a JSON number to an exact Decimal, rejecting non-finite values."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str, Decimal)):
        raise TneaRuleError(f"{field} must be a number, got {type(value).__name__}.")
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        raise TneaRuleError(f"{field} must be a number, got {value!r}.") from None
    if not number.is_finite():
        raise TneaRuleError(f"{field} must be finite, got {value!r}.")
    return number


def _positive_decimal(value: Any, *, field: str) -> Decimal:
    number = _as_decimal(value, field=field)
    if number <= 0:
        raise TneaRuleError(f"{field} must be greater than zero, got {number}.")
    return number


def _subject_decimals(value: Any, *, field: str) -> Mapping[str, Decimal]:
    """Validate a mathematics/physics/chemistry mapping of positive numbers."""
    if not isinstance(value, Mapping):
        raise TneaRuleError(f"{field} must be an object, got {type(value).__name__}.")
    unknown = sorted(str(key) for key in value if key not in SUBJECTS)
    if unknown:
        raise TneaRuleError(f"{field} has unknown subjects: {', '.join(unknown)}.")
    parsed: dict[str, Decimal] = {}
    for subject in SUBJECTS:
        if subject not in value:
            raise TneaRuleError(f"{field}.{subject} is missing.")
        parsed[subject] = _positive_decimal(value[subject], field=f"{field}.{subject}")
    return MappingProxyType(parsed)


def _rounding_confirmed(mapping: Mapping[str, Any]) -> bool:
    """Only an explicit boolean confirms rounding; free-text notes never do."""
    if "rounding_confirmed" in mapping:
        value = mapping["rounding_confirmed"]
        if not isinstance(value, bool):
            raise TneaRuleError("rounding_confirmed must be true or false.")
        return value
    if "rounding" in mapping:
        note = mapping["rounding"]
        if not isinstance(note, str) or not note.strip():
            raise TneaRuleError(
                "rounding must be a non-empty text note when rounding_confirmed is absent."
            )
        return False
    raise TneaRuleError("rounding_confirmed (or a rounding note) is missing from the rule value.")


@dataclass(frozen=True)
class CutoffFormula:
    """The official TNEA cutoff formula for one examination year.

    ``subject_maxima`` and ``weights`` are keyed by ``mathematics``, ``physics``
    and ``chemistry``. All arithmetic fields are exact Decimals.

    ``rounding_confirmed`` is true only when the stored rule carries an
    explicit ``rounding_confirmed: true``; a free-text ``rounding`` note leaves
    it false because the official rounding rule is not confirmed.
    """

    maximum_total: Decimal
    subject_maxima: Mapping[str, Decimal]
    normalised_subject_max: Decimal
    weights: Mapping[str, Decimal]
    rounding_confirmed: bool
    published_aggregate_decimals: int

    def __post_init__(self) -> None:
        maximum_total = _positive_decimal(self.maximum_total, field="maximum_total")
        normalised_subject_max = _positive_decimal(
            self.normalised_subject_max, field="normalised_subject_max"
        )
        if not isinstance(self.rounding_confirmed, bool):
            raise TneaRuleError("rounding_confirmed must be true or false.")
        decimals = self.published_aggregate_decimals
        if isinstance(decimals, bool) or not isinstance(decimals, int):
            raise TneaRuleError("published_aggregate_decimals must be an integer.")
        if decimals < 0:
            raise TneaRuleError(
                f"published_aggregate_decimals must not be negative, got {decimals}."
            )
        object.__setattr__(self, "maximum_total", maximum_total)
        object.__setattr__(self, "normalised_subject_max", normalised_subject_max)
        object.__setattr__(
            self, "subject_maxima", _subject_decimals(self.subject_maxima, field="subject_maxima")
        )
        object.__setattr__(self, "weights", _subject_decimals(self.weights, field="weights"))

    @classmethod
    def from_rule_value(cls, mapping: Mapping[str, Any]) -> CutoffFormula:
        if not isinstance(mapping, Mapping):
            raise TneaRuleError("Cutoff formula rule value must be an object.")
        required = (
            "maximum_total",
            "subject_maxima",
            "normalised_subject_max",
            "weights",
            "published_aggregate_decimals",
        )
        missing = [key for key in required if key not in mapping]
        if missing:
            raise TneaRuleError(f"Cutoff formula is missing: {', '.join(missing)}.")
        return cls(
            maximum_total=mapping["maximum_total"],
            subject_maxima=mapping["subject_maxima"],
            normalised_subject_max=mapping["normalised_subject_max"],
            weights=mapping["weights"],
            rounding_confirmed=_rounding_confirmed(mapping),
            published_aggregate_decimals=mapping["published_aggregate_decimals"],
        )


@dataclass(frozen=True)
class MinimumEligibility:
    """Minimum PCM average percentage required to apply, by category code.

    Category codes are matched exactly as stored; an unknown code has no
    minimum and must never fall back to another category such as OC.
    """

    pcm_average_percent: Mapping[str, Decimal]

    def __post_init__(self) -> None:
        value = self.pcm_average_percent
        if not isinstance(value, Mapping):
            raise TneaRuleError(
                f"pcm_average_percent must be an object, got {type(value).__name__}."
            )
        if not value:
            raise TneaRuleError("pcm_average_percent must contain at least one category.")
        parsed: dict[str, Decimal] = {}
        for code, minimum in value.items():
            if not isinstance(code, str) or not code.strip():
                raise TneaRuleError(f"Category codes must be non-empty text, got {code!r}.")
            number = _as_decimal(minimum, field=f"pcm_average_percent[{code}]")
            if number < 0 or number > 100:
                raise TneaRuleError(
                    f"pcm_average_percent[{code}] must be between 0 and 100, got {number}."
                )
            parsed[code] = number
        object.__setattr__(self, "pcm_average_percent", MappingProxyType(parsed))

    def minimum_for(self, category_code: str) -> Decimal | None:
        """The stored minimum for a category, or None when the code is unknown."""
        return self.pcm_average_percent.get(category_code)

    @classmethod
    def from_rule_value(cls, mapping: Mapping[str, Any]) -> MinimumEligibility:
        if not isinstance(mapping, Mapping):
            raise TneaRuleError("Minimum eligibility rule value must be an object.")
        if "pcm_average_percent" not in mapping:
            raise TneaRuleError("Minimum eligibility is missing: pcm_average_percent.")
        return cls(pcm_average_percent=mapping["pcm_average_percent"])


@dataclass(frozen=True)
class InterSeMerit:
    """The ordered tie-break keys used when TNEA cutoff marks are equal."""

    order: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.order:
            raise TneaRuleError("Inter-se merit order must contain at least one tie-break key.")
        for key in self.order:
            if not isinstance(key, str) or not key.strip():
                raise TneaRuleError(f"Tie-break keys must be non-empty text, got {key!r}.")
        if len(set(self.order)) != len(self.order):
            raise TneaRuleError("Inter-se merit order must not repeat a tie-break key.")

    @classmethod
    def from_rule_value(cls, mapping: Mapping[str, Any]) -> InterSeMerit:
        if not isinstance(mapping, Mapping):
            raise TneaRuleError("Inter-se merit rule value must be an object.")
        if "order" not in mapping:
            raise TneaRuleError("Inter-se merit is missing: order.")
        raw = mapping["order"]
        if isinstance(raw, (str, bytes)) or not isinstance(raw, Sequence):
            raise TneaRuleError("Inter-se merit order must be a list of tie-break keys.")
        keys: list[str] = []
        for key in raw:
            if not isinstance(key, str):
                raise TneaRuleError(f"Tie-break keys must be text, got {type(key).__name__}.")
            keys.append(key)
        return cls(order=tuple(keys))
