"""The structured explanation the API serialises for one recommendation.

There is no generated prose here: the UI renders fixed templates from these
fields. Every record that fed the decision is carried along with its source and
verification timestamp.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from app.engine.banding import BandDecision
from app.engine.types import Band, ComparableRecord, ComparisonResult, MarginUnit, QualityFlag


@dataclass(frozen=True)
class Explanation:
    """A band decision with the evidence behind it.

    ``last_verified_at`` is the oldest verification timestamp among the records
    used, so it is the freshness bound for the whole comparison.
    """

    band: Band
    margin: Decimal | None
    margin_unit: MarginUnit | None
    records_used: tuple[ComparableRecord, ...]
    flags: tuple[QualityFlag, ...]
    rule_not_confirmed: bool
    last_verified_at: datetime | None


def build_explanation(
    decision: BandDecision,
    comparison: ComparisonResult | None,
    *,
    rule_not_confirmed: bool = False,
) -> Explanation:
    """Assemble the explanation for ``decision``.

    ``rule_not_confirmed`` adds the ``rule_not_confirmed`` quality flag.
    """
    flags = list(decision.flags)
    if rule_not_confirmed and QualityFlag.RULE_NOT_CONFIRMED not in flags:
        flags.append(QualityFlag.RULE_NOT_CONFIRMED)

    records_used = comparison.records_used if comparison is not None else ()
    verified = [record.verified_at for record in records_used if record.verified_at is not None]

    return Explanation(
        band=decision.band,
        margin=decision.margin,
        margin_unit=decision.margin_unit,
        records_used=records_used,
        flags=tuple(flags),
        rule_not_confirmed=rule_not_confirmed,
        last_verified_at=min(verified) if verified else None,
    )
