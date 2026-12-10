"""Golden and property tests for the pure TNEA cutoff calculator and rule parsing."""

from __future__ import annotations

import ast
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

import pytest

import app.domain.tnea as tnea
from app.domain.tnea.calculator import (
    InvalidMarksError,
    SubjectMarks,
    calculate_cutoff,
    format_cutoff,
)
from app.domain.tnea.rules import CutoffFormula, InterSeMerit, TneaRuleError

# The stored shape from the official 2025/2026 TNEA brochure rule.
OFFICIAL_FORMULA_VALUE: dict[str, Any] = {
    "maximum_total": 200,
    "subject_maxima": {"mathematics": 100, "physics": 50, "chemistry": 50},
    "normalised_subject_max": 100,
    "weights": {"mathematics": 1.0, "physics": 0.5, "chemistry": 0.5},
    "rounding": "not specified in the official document",
    "published_aggregate_decimals": 3,
}


def _formula(value: dict[str, Any] | None = None) -> CutoffFormula:
    return CutoffFormula.from_rule_value(OFFICIAL_FORMULA_VALUE if value is None else value)


def _marks(mathematics: str, physics: str, chemistry: str) -> SubjectMarks:
    return SubjectMarks(Decimal(mathematics), Decimal(physics), Decimal(chemistry))


# --- golden calculator cases -------------------------------------------------


def test_official_formula_golden_case() -> None:
    result = calculate_cutoff(_marks("95", "90", "88"), _formula())

    # 95 * 1 + 90 * 0.5 + 88 * 0.5 = 95 + 45 + 44 = 184.
    assert result.value == Decimal("184.00")
    assert result.maximum == Decimal(200)
    assert result.components == {
        "mathematics": Decimal("95"),
        "physics": Decimal("45.0"),
        "chemistry": Decimal("44.0"),
    }
    assert result.rounding_confirmed is False
    assert result.published_decimals == 3
    assert result.exact_cutoff_supported is True
    assert format_cutoff(result) == "184.000"


def test_maximum_marks_give_the_maximum_cutoff() -> None:
    result = calculate_cutoff(_marks("100", "100", "100"), _formula())

    assert result.value == Decimal(200)
    assert result.maximum == Decimal(200)
    assert format_cutoff(result) == "200.000"


def test_zero_marks_give_zero() -> None:
    result = calculate_cutoff(_marks("0", "0", "0"), _formula())

    assert result.value == Decimal(0)
    assert format_cutoff(result) == "0.000"


@pytest.mark.parametrize(
    ("mathematics", "physics", "chemistry"),
    [("0", "100", "0"), ("100", "0", "100"), ("0.001", "99.999", "50")],
)
def test_boundary_marks_are_accepted(mathematics: str, physics: str, chemistry: str) -> None:
    result = calculate_cutoff(_marks(mathematics, physics, chemistry), _formula())

    assert Decimal(0) <= result.value <= result.maximum


def test_exact_decimal_is_never_rounded() -> None:
    result = calculate_cutoff(_marks("95", "84.333", "84.333"), _formula())

    # 95 + 42.1665 + 42.1665 = 179.333 exactly (Decimal keeps the extra scale).
    assert result.value == Decimal("179.333")
    assert result.value.as_tuple().exponent == -4
    assert format_cutoff(result) == "179.333"


def test_display_rounding_does_not_change_the_stored_value() -> None:
    result = calculate_cutoff(_marks("95", "84.3335", "84.3335"), _formula())

    assert result.value == Decimal("179.3335")
    assert format_cutoff(result) == "179.334"


def test_weights_come_from_the_rule_not_the_code() -> None:
    formula = _formula(
        {
            **OFFICIAL_FORMULA_VALUE,
            "maximum_total": 150,
            "subject_maxima": {"mathematics": 100, "physics": 25, "chemistry": 25},
            "weights": {"mathematics": 1.0, "physics": 0.25, "chemistry": 0.25},
        }
    )

    result = calculate_cutoff(_marks("100", "100", "100"), formula)

    assert result.value == Decimal(150)


def test_marks_are_not_normalised_here() -> None:
    result = calculate_cutoff(_marks("95", "90", "88"), _formula(), marks_are_normalised=False)

    assert result.value == Decimal("184.00")
    assert result.exact_cutoff_supported is False


def test_same_inputs_give_the_same_result() -> None:
    marks = _marks("95", "90", "88")
    formula = _formula()

    first = calculate_cutoff(marks, formula)
    second = calculate_cutoff(marks, formula)

    assert first == second
    assert first.components == second.components


def test_more_marks_never_lower_the_cutoff() -> None:
    formula = _formula()
    base = _marks("50", "50", "50")
    base_value = calculate_cutoff(base, formula).value

    for field in ("mathematics", "physics", "chemistry"):
        raised = base.as_mapping()
        raised = {**raised, field: raised[field] + Decimal(1)}
        result = calculate_cutoff(
            SubjectMarks(
                mathematics=raised["mathematics"],
                physics=raised["physics"],
                chemistry=raised["chemistry"],
            ),
            formula,
        )
        assert result.value > base_value


# --- mark validation ---------------------------------------------------------


def test_negative_mark_is_rejected_with_its_field() -> None:
    with pytest.raises(InvalidMarksError) as excinfo:
        calculate_cutoff(_marks("-1", "90", "88"), _formula())

    assert excinfo.value.fields == ("mathematics",)
    assert "mathematics" in str(excinfo.value)


def test_mark_above_normalised_maximum_is_rejected() -> None:
    with pytest.raises(InvalidMarksError) as excinfo:
        calculate_cutoff(_marks("95", "100.001", "88"), _formula())

    assert excinfo.value.fields == ("physics",)
    assert "physics" in str(excinfo.value)


def test_every_invalid_field_is_listed() -> None:
    with pytest.raises(InvalidMarksError) as excinfo:
        calculate_cutoff(_marks("-5", "101", "88"), _formula())

    assert excinfo.value.fields == ("mathematics", "physics")
    assert set(excinfo.value.problems) == {"mathematics", "physics"}


def test_marks_are_not_clamped() -> None:
    marks = _marks("-5", "101", "88")

    with pytest.raises(InvalidMarksError):
        calculate_cutoff(marks, _formula())

    assert marks.mathematics == Decimal(-5)
    assert marks.physics == Decimal(101)


def test_float_marks_are_rejected_for_exactness() -> None:
    with pytest.raises(TypeError, match="mathematics"):
        SubjectMarks(cast(Any, 95.0), Decimal(90), Decimal(88))


def test_int_marks_are_kept_exact() -> None:
    from_int = SubjectMarks(cast(Any, 95), cast(Any, 90), cast(Any, 88))

    assert from_int == _marks("95", "90", "88")


# --- rule parsing ------------------------------------------------------------


@pytest.mark.parametrize(
    "missing_key",
    [
        "maximum_total",
        "subject_maxima",
        "normalised_subject_max",
        "weights",
        "published_aggregate_decimals",
    ],
)
def test_cutoff_formula_requires_every_field(missing_key: str) -> None:
    value = {key: item for key, item in OFFICIAL_FORMULA_VALUE.items() if key != missing_key}

    with pytest.raises(TneaRuleError, match=missing_key):
        CutoffFormula.from_rule_value(value)


def test_cutoff_formula_requires_rounding_information() -> None:
    value = {key: item for key, item in OFFICIAL_FORMULA_VALUE.items() if key != "rounding"}

    with pytest.raises(TneaRuleError, match="rounding"):
        CutoffFormula.from_rule_value(value)


def test_free_text_rounding_never_confirms_rounding() -> None:
    formula = _formula({**OFFICIAL_FORMULA_VALUE, "rounding": "round to 3 decimals"})

    assert formula.rounding_confirmed is False


def test_explicit_rounding_flag_is_honoured() -> None:
    formula = _formula({**OFFICIAL_FORMULA_VALUE, "rounding_confirmed": True})

    assert formula.rounding_confirmed is True


def test_rounding_flag_must_be_boolean() -> None:
    with pytest.raises(TneaRuleError, match="rounding_confirmed"):
        _formula({**OFFICIAL_FORMULA_VALUE, "rounding_confirmed": "yes"})


@pytest.mark.parametrize("decimals", [3.0, True, -1])
def test_published_decimals_must_be_a_non_negative_integer(decimals: Any) -> None:
    with pytest.raises(TneaRuleError, match="published_aggregate_decimals"):
        _formula({**OFFICIAL_FORMULA_VALUE, "published_aggregate_decimals": decimals})


def test_subject_maxima_must_cover_every_subject() -> None:
    value = {
        **OFFICIAL_FORMULA_VALUE,
        "subject_maxima": {"mathematics": 100, "chemistry": 50},
    }

    with pytest.raises(TneaRuleError, match="physics"):
        _formula(value)


def test_weights_must_be_positive() -> None:
    value = {
        **OFFICIAL_FORMULA_VALUE,
        "weights": {"mathematics": 1.0, "physics": 0.5, "chemistry": 0},
    }

    with pytest.raises(TneaRuleError, match="chemistry"):
        _formula(value)


def test_unknown_subject_is_rejected() -> None:
    value = {
        **OFFICIAL_FORMULA_VALUE,
        "weights": {"mathematics": 1.0, "physics": 0.5, "chemistry": 0.5, "biology": 0.1},
    }

    with pytest.raises(TneaRuleError, match="biology"):
        _formula(value)


def test_non_numeric_weight_is_rejected() -> None:
    value = {
        **OFFICIAL_FORMULA_VALUE,
        "weights": {"mathematics": 1.0, "physics": "half", "chemistry": 0.5},
    }

    with pytest.raises(TneaRuleError, match="physics"):
        _formula(value)


def test_non_object_rule_value_is_rejected() -> None:
    with pytest.raises(TneaRuleError, match="object"):
        CutoffFormula.from_rule_value(cast(Any, ["not", "an", "object"]))


# --- inter-se merit ----------------------------------------------------------


def test_inter_se_merit_keeps_the_official_order() -> None:
    merit = InterSeMerit.from_rule_value(
        {"order": ["mathematics_percentage", "physics_percentage", "date_of_birth"]}
    )

    assert merit.order == (
        "mathematics_percentage",
        "physics_percentage",
        "date_of_birth",
    )


def test_inter_se_merit_does_not_hard_code_tie_break_keys() -> None:
    merit = InterSeMerit.from_rule_value({"order": ["a_new_official_key"]})

    assert merit.order == ("a_new_official_key",)


@pytest.mark.parametrize("order", [[], ["same", "same"], "not-a-list", [1]])
def test_inter_se_merit_rejects_malformed_orders(order: Any) -> None:
    with pytest.raises(TneaRuleError):
        InterSeMerit.from_rule_value({"order": order})


def test_inter_se_merit_requires_the_order_key() -> None:
    with pytest.raises(TneaRuleError, match="order"):
        InterSeMerit.from_rule_value({})


# --- purity ------------------------------------------------------------------

FORBIDDEN_IMPORT_ROOTS: tuple[str, ...] = (
    "app.api",
    "app.db",
    "app.research",
    "app.services",
    "aiohttp",
    "alembic",
    "bs4",
    "celery",
    "http",
    "httpx",
    "pandas",
    "pdfplumber",
    "playwright",
    "psycopg",
    "redis",
    "requests",
    "scrapy",
    "socket",
    "sqlalchemy",
    "urllib",
)


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            modules.add(node.module)
    return modules


def test_domain_package_imports_no_db_or_network_modules() -> None:
    assert tnea.__file__ is not None
    package_dir = Path(tnea.__file__).resolve().parent
    imported: set[str] = set()
    for path in package_dir.glob("*.py"):
        imported |= _imported_modules(path)

    forbidden = sorted(
        module
        for module in imported
        if any(module == root or module.startswith(f"{root}.") for root in FORBIDDEN_IMPORT_ROOTS)
    )
    assert forbidden == []
