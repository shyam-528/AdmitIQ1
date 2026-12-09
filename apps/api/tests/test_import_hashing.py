"""Pure natural-key and content hashing for imported admission records."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest

from app.research.imports.hashing import (
    AdmissionRecordKey,
    canonical_decimal,
    content_hash,
    natural_key_hash,
)

KEY = AdmissionRecordKey(
    admission_system="TEST-SYS",
    examination="TEST-EXAM",
    examination_year=2025,
    round_code="R1",
    quota_code="GQ",
    category_code="GEN",
    college="TEST-COL",
    course="TEST-CRS",
    metric_type="TNEA_CUTOFF_MARK",
)


def _content(
    *,
    opening_value: Decimal | None = None,
    closing_value: Decimal | None = Decimal("150.5"),
    seat_count: int | None = None,
) -> str:
    return content_hash(
        KEY,
        opening_value=opening_value,
        closing_value=closing_value,
        seat_count=seat_count,
    )


def test_natural_key_hash_is_a_deterministic_sha256() -> None:
    digest = natural_key_hash(KEY)
    assert digest == natural_key_hash(KEY)
    assert len(digest) == 64
    assert set(digest) <= set("0123456789abcdef")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("admission_system", "OTHER-SYS"),
        ("examination", "OTHER-EXAM"),
        ("examination_year", 2024),
        ("round_code", "R2"),
        ("quota_code", "OQ"),
        ("category_code", "OBC"),
        ("college", "OTHER-COL"),
        ("course", "OTHER-CRS"),
        ("metric_type", "JEE_MAIN_RANK"),
    ],
)
def test_every_natural_key_field_changes_the_hash(field: str, value: Any) -> None:
    assert natural_key_hash(KEY) != natural_key_hash(replace(KEY, **{field: value}))


def test_content_hash_changes_with_measured_values() -> None:
    base = _content()
    assert base != _content(closing_value=Decimal("150.6"))
    assert base != _content(opening_value=Decimal("140"))
    assert base != _content(seat_count=10)


def test_content_hash_keeps_missing_and_zero_distinct() -> None:
    assert _content(opening_value=None) != _content(opening_value=Decimal("0"))
    assert _content(seat_count=None) != _content(seat_count=0)


def test_content_hash_treats_equal_decimals_as_equal() -> None:
    assert _content(closing_value=Decimal("150.5000")) == _content(closing_value=Decimal("150.5"))
    assert _content(opening_value=Decimal("100")) == _content(opening_value=Decimal("100.000"))


def test_canonical_decimal() -> None:
    assert canonical_decimal(None) is None
    assert canonical_decimal(Decimal("0.0000")) == "0"
    assert canonical_decimal(Decimal("-0.0")) == "0"
    assert canonical_decimal(Decimal("100.5000")) == "100.5"
    assert canonical_decimal(Decimal("1E+2")) == "100"
