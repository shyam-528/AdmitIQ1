"""Golden tests for the pure TNEA minimum-eligibility check."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, cast

import pytest

from app.domain.tnea.calculator import InvalidMarksError, SubjectMarks
from app.domain.tnea.eligibility import check_eligibility
from app.domain.tnea.rules import MinimumEligibility, TneaRuleError

CATEGORY_MINIMA: dict[str, Decimal] = {
    "OC": Decimal("45.0"),
    "BC": Decimal("40.0"),
    "BCM": Decimal("40.0"),
    "MBC_DNC": Decimal("40.0"),
    "SC": Decimal("40.0"),
    "SCA": Decimal("40.0"),
    "ST": Decimal("40.0"),
}

MINIMUMS = MinimumEligibility.from_rule_value(
    {
        "pcm_average_percent": CATEGORY_MINIMA,
        "rounding": (
            "rounding of marks and normalised marks is not considered for minimum eligibility"
        ),
    }
)


def _marks(mathematics: str, physics: str, chemistry: str) -> SubjectMarks:
    return SubjectMarks(Decimal(mathematics), Decimal(physics), Decimal(chemistry))


# --- boundaries --------------------------------------------------------------


def test_exactly_at_the_oc_minimum_is_eligible() -> None:
    result = check_eligibility(_marks("45", "45", "45"), "OC", MINIMUMS)

    assert result.eligible is True
    assert result.pcm_average == Decimal(45)
    assert result.required_minimum == Decimal("45.0")


def test_just_below_the_oc_minimum_is_not_eligible() -> None:
    result = check_eligibility(_marks("44.99", "44.99", "44.99"), "OC", MINIMUMS)

    assert result.eligible is False
    assert result.pcm_average == Decimal("44.99")
    assert result.required_minimum == Decimal("45.0")


def test_just_above_the_oc_minimum_is_eligible() -> None:
    result = check_eligibility(_marks("45.01", "45", "45"), "OC", MINIMUMS)

    assert result.eligible is True


def test_average_that_would_round_to_the_minimum_is_still_ineligible() -> None:
    result = check_eligibility(_marks("44.9999", "45", "45"), "OC", MINIMUMS)

    # Display rounding would show 45.000, but the exact average is below 45.
    assert result.pcm_average.quantize(Decimal("0.001")) == Decimal("45.000")
    assert result.eligible is False


# --- categories --------------------------------------------------------------


@pytest.mark.parametrize(("category", "minimum"), CATEGORY_MINIMA.items())
def test_every_category_uses_its_own_minimum(category: str, minimum: Decimal) -> None:
    result = check_eligibility(SubjectMarks(minimum, minimum, minimum), category, MINIMUMS)

    assert result.eligible is True
    assert result.required_minimum == minimum


def test_unknown_category_is_not_eligible() -> None:
    result = check_eligibility(_marks("50", "50", "50"), "EWS", MINIMUMS)

    assert result.eligible is False
    assert result.required_minimum is None
    assert "EWS" in result.reason
    assert "Unknown category" in result.reason


def test_unknown_category_never_falls_back_to_oc() -> None:
    # 50 would clear the OC minimum; an unknown code must not borrow it.
    result = check_eligibility(_marks("50", "50", "50"), "oc", MINIMUMS)

    assert MINIMUMS.minimum_for("OC") == Decimal("45.0")
    assert result.eligible is False
    assert result.required_minimum is None


def test_empty_minimum_table_cannot_make_anyone_eligible() -> None:
    empty = MinimumEligibility.from_rule_value({"pcm_average_percent": {"OC": "45"}})

    assert check_eligibility(_marks("100", "100", "100"), "BC", empty).eligible is False


# --- exact arithmetic --------------------------------------------------------


def test_repeating_average_is_compared_without_rounding() -> None:
    # 40 + 40 + 39 = 119; 119 / 3 = 39.666...
    marks = _marks("40", "40", "39")
    at_39_67 = MinimumEligibility.from_rule_value({"pcm_average_percent": {"OC": "39.67"}})
    at_39_66 = MinimumEligibility.from_rule_value({"pcm_average_percent": {"OC": "39.66"}})

    below = check_eligibility(marks, "OC", at_39_67)
    above = check_eligibility(marks, "OC", at_39_66)

    assert below.pcm_average == Decimal(119) / Decimal(3)
    assert below.eligible is False
    assert above.eligible is True


def test_pcm_average_is_the_exact_sum_over_three() -> None:
    result = check_eligibility(_marks("95", "90", "88"), "OC", MINIMUMS)

    assert result.pcm_average == Decimal(273) / Decimal(3)
    assert result.pcm_average == Decimal(91)


def test_same_inputs_give_the_same_result() -> None:
    marks = _marks("50", "45", "40")

    first = check_eligibility(marks, "BC", MINIMUMS)
    second = check_eligibility(marks, "BC", MINIMUMS)

    assert first == second


# --- nativity ----------------------------------------------------------------


def test_nativity_is_exposed_but_never_hard_failed() -> None:
    result = check_eligibility(_marks("45", "45", "45"), "OC", MINIMUMS)

    assert result.eligible is True
    assert result.requires_tamil_nadu_native is True


# --- invalid marks -----------------------------------------------------------


def test_negative_marks_are_rejected() -> None:
    with pytest.raises(InvalidMarksError) as excinfo:
        check_eligibility(_marks("-1", "40", "40"), "OC", MINIMUMS)

    assert excinfo.value.fields == ("mathematics",)


# --- rule parsing ------------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [
        {},
        {"OC": -1},
        {"OC": 101},
        {"OC": "not a number"},
        {"": 45},
    ],
)
def test_minimum_eligibility_rejects_malformed_values(value: dict[str, Any]) -> None:
    with pytest.raises(TneaRuleError):
        MinimumEligibility.from_rule_value({"pcm_average_percent": value})


def test_minimum_eligibility_requires_the_mapping() -> None:
    with pytest.raises(TneaRuleError, match="pcm_average_percent"):
        MinimumEligibility.from_rule_value({})


def test_minimum_eligibility_rejects_non_object_rule_value() -> None:
    with pytest.raises(TneaRuleError, match="object"):
        MinimumEligibility.from_rule_value(cast(Any, ["OC"]))


def test_minimum_for_unknown_category_is_none() -> None:
    assert MINIMUMS.minimum_for("EWS") is None
