"""Deterministic hashing for imported admission records.

The natural key identifies *what* a record is about; the content hash adds the
measured values. Two rows with the same natural key but different content are
different versions of the same fact and must both be kept, while an identical
row from the same source document can be de-duplicated.

Only stable codes enter the hash (never database UUIDs), so the same source row
hashes identically in every environment. This module is pure: no database,
network or clock access.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any


@dataclass(frozen=True)
class AdmissionRecordKey:
    """The identifying fields of one admission record, as normalised codes."""

    admission_system: str
    examination: str
    examination_year: int
    round_code: str
    quota_code: str
    category_code: str
    college: str
    course: str
    metric_type: str

    def as_payload(self) -> dict[str, Any]:
        """Canonical mapping whose field names match the documented natural key."""
        return {
            "admission_system": self.admission_system,
            "examination": self.examination,
            "examination_year": self.examination_year,
            "round": self.round_code,
            "quota": self.quota_code,
            "category": self.category_code,
            "college": self.college,
            "course": self.course,
            "metric_type": self.metric_type,
        }


def canonical_decimal(value: Decimal | None) -> str | None:
    """Render a decimal without insignificant zeros, so 100, 100.0 and 100.0000 match."""
    if value is None:
        return None
    if not value.is_finite():
        return str(value)
    if value == 0:
        return "0"
    return format(value.normalize(), "f")


def _sha256(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def natural_key_hash(key: AdmissionRecordKey) -> str:
    """SHA-256 of the canonical natural key."""
    return _sha256(key.as_payload())


def content_hash(
    key: AdmissionRecordKey,
    *,
    opening_value: Decimal | None,
    closing_value: Decimal | None,
    seat_count: int | None,
) -> str:
    """SHA-256 of the natural key plus the measured values."""
    payload = key.as_payload()
    payload["opening_value"] = canonical_decimal(opening_value)
    payload["closing_value"] = canonical_decimal(closing_value)
    payload["seat_count"] = seat_count
    return _sha256(payload)
