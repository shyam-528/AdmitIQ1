"""Declarative pathway and form-field configuration.

A pathway form is data, not code: the web client (Zod) and the API (Pydantic)
validate student input from the same JSON definition, so adding a pathway means
adding configuration, not a new page.

These definitions describe *what to ask*, never how to score an answer. Cutoff
formulas, category lists and eligibility rules come from versioned official rule
data; a field whose accepted values or rule is not confirmed yet carries
``needs_verification`` and must not be guessed.
"""

from __future__ import annotations

import re
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class FieldInputType(StrEnum):
    """How the client renders a form field and which JSON value it accepts."""

    TEXT = "text"
    NUMBER = "number"
    SELECT = "select"
    MULTISELECT = "multiselect"
    CHECKBOX = "checkbox"


class FieldOption(BaseModel):
    """One allowed value of a select or multiselect field."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    value: str = Field(min_length=1)
    label: str = Field(min_length=1)


class PathwayField(BaseModel):
    """One student input in a pathway form.

    ``options`` is null when the accepted values come from verified catalogue
    data that is not loaded yet. Such fields never invent values: the option
    list stays empty until the catalogue or official rule data exists.
    ``needs_verification`` marks a field whose accepted values or eligibility
    rule must be confirmed against an official notification before use.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    label: str = Field(min_length=1)
    input_type: FieldInputType
    required: bool = True
    options: list[FieldOption] | None = None
    min: float | None = None
    max: float | None = None
    pattern: str | None = None
    unit: str | None = None
    help_text: str | None = None
    needs_verification: bool = False

    @field_validator("pattern")
    @classmethod
    def _pattern_must_compile(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                re.compile(value)
            except re.error as exc:
                raise ValueError(f"pattern is not a valid regular expression: {exc}") from exc
        return value

    @model_validator(mode="after")
    def _check_consistency(self) -> PathwayField:
        if self.options is not None:
            if self.input_type not in (FieldInputType.SELECT, FieldInputType.MULTISELECT):
                raise ValueError("options are only allowed for select and multiselect fields")
            values = [option.value for option in self.options]
            if len(values) != len(set(values)):
                raise ValueError("option values must be unique")
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError("min must not be greater than max")
        if self.input_type is FieldInputType.NUMBER and self.pattern is not None:
            raise ValueError("number fields are validated with min/max, not a pattern")
        return self


class PathwayDefinition(BaseModel):
    """A complete pathway form definition served to the web client."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    fields: list[PathwayField] = Field(min_length=1)

    @model_validator(mode="after")
    def _field_ids_must_be_unique(self) -> PathwayDefinition:
        ids = [field.id for field in self.fields]
        if len(ids) != len(set(ids)):
            raise ValueError("field ids must be unique within a pathway")
        return self


class PathwaySummary(BaseModel):
    """Compact pathway entry returned by the list endpoint."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    name: str
    description: str

    @classmethod
    def from_definition(cls, definition: PathwayDefinition) -> PathwaySummary:
        """Build the summary view of a full definition."""
        return cls(id=definition.id, name=definition.name, description=definition.description)
