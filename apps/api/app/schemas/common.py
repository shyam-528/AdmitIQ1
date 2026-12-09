"""Shared Pydantic building blocks for request and response schemas.

Decimal values (fees, confidence, coordinates, durations) are serialised as
JSON strings so exact precision survives the trip to JavaScript clients, which
represent every number as an IEEE-754 float. Python-mode dumps keep the
``Decimal`` object.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer


class ORMModel(BaseModel):
    """Base for read schemas built directly from SQLAlchemy rows."""

    model_config = ConfigDict(from_attributes=True)


def _serialise_decimal(value: Decimal) -> str:
    return str(value)


DECIMAL_STRING_SERIALISER = PlainSerializer(_serialise_decimal, return_type=str, when_used="json")


DecimalString = Annotated[
    Decimal,
    Field(
        description=(
            "Decimal value. JSON represents it as a string to preserve exact "
            "precision (JavaScript numbers are IEEE-754 floats)."
        )
    ),
    DECIMAL_STRING_SERIALISER,
]
"""A ``Decimal`` that becomes an exact decimal string in JSON output."""

Latitude = Annotated[
    Decimal,
    Field(ge=-90, le=90, description="WGS-84 latitude in degrees (-90 to 90)."),
    DECIMAL_STRING_SERIALISER,
]
Longitude = Annotated[
    Decimal,
    Field(ge=-180, le=180, description="WGS-84 longitude in degrees (-180 to 180)."),
    DECIMAL_STRING_SERIALISER,
]
DurationYears = Annotated[
    Decimal,
    Field(
        ge=0,
        le=99,
        decimal_places=1,
        description="Course duration in years with at most one decimal place.",
    ),
    DECIMAL_STRING_SERIALISER,
]
FeeAmount = Annotated[
    Decimal,
    Field(
        ge=0,
        le=Decimal("9999999999.99"),
        decimal_places=2,
        description="Fee amount in the row currency (at most two decimal places).",
    ),
    DECIMAL_STRING_SERIALISER,
]


def reject_explicit_nulls(model: BaseModel, fields: tuple[str, ...]) -> None:
    """Reject an explicitly supplied ``null`` for a column that cannot be null.

    Omitted fields stay unchanged; only fields the client actually sent as
    ``null`` are rejected, with the same 422 problem-details response as any
    other validation error.
    """
    supplied = model.model_fields_set
    nulled = [field for field in fields if field in supplied and getattr(model, field) is None]
    if nulled:
        raise ValueError(f"Fields cannot be null: {', '.join(nulled)}.")
