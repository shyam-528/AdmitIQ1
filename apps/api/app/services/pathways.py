"""Load pathway form definitions from JSON configuration.

Definitions live in ``app/config/pathways/<id>.json`` and are validated with
the Pydantic models on first use. This module performs no database access: the
form schema is static configuration, while official per-year rules live in
versioned rule data.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from app.schemas.pathway import PathwayDefinition, PathwaySummary

PATHWAYS_DIR = Path(__file__).resolve().parent.parent / "config" / "pathways"


@lru_cache(maxsize=1)
def _definitions() -> dict[str, PathwayDefinition]:
    """Read and validate every pathway JSON file, keyed by pathway id."""
    definitions: dict[str, PathwayDefinition] = {}
    for path in sorted(PATHWAYS_DIR.glob("*.json")):
        definition = PathwayDefinition.model_validate_json(path.read_text(encoding="utf-8"))
        if definition.id != path.stem:
            raise ValueError(
                f"pathway id {definition.id!r} does not match file name {path.name!r}"
            )
        definitions[definition.id] = definition
    if not definitions:
        raise RuntimeError(f"no pathway definitions found in {PATHWAYS_DIR}")
    return definitions


def list_pathways() -> list[PathwayDefinition]:
    """Return every pathway definition in stable (id-sorted) order."""
    return sorted(_definitions().values(), key=lambda definition: definition.id)


def list_pathway_summaries() -> list[PathwaySummary]:
    """Return the compact list view of every pathway."""
    return [PathwaySummary.from_definition(definition) for definition in list_pathways()]


def get_pathway(pathway_id: str) -> PathwayDefinition | None:
    """Return one pathway definition, or ``None`` for an unknown id."""
    return _definitions().get(pathway_id)
