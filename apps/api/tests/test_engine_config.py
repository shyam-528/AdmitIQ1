"""Tests for versioned banding configuration loading and engine purity."""

from __future__ import annotations

import ast
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

import app.engine
from app.engine.banding import BandingThresholds
from app.engine.config import (
    BANDING_CONFIG_DIR,
    BandingConfig,
    BandingConfigError,
    banding_for,
    load_banding_config,
)


def base_config() -> dict[str, Any]:
    """A valid synthetic configuration; tests override one field at a time."""
    return {
        "version": 1,
        "methodology_version": "test.1",
        "system_code": "TNEA",
        "metric_type": "TNEA_CUTOFF_MARK",
        "likely_margin": 5.0,
        "likely_earlier_tolerance": 2.0,
        "max_earlier_weak_years": 0,
        "possible_band": 5.0,
        "ambitious_limit": 15.0,
        "recency_weights": [1.0, 0.6, 0.3],
        "volatility_threshold": 10.0,
        "minimum_years_for_likely": 2,
    }


def write_config(tmp_path: Path, value: Any) -> Path:
    path = tmp_path / "tnea.json"
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


# --- the shipped configuration -------------------------------------------------


def test_shipped_tnea_config_loads() -> None:
    config = banding_for("TNEA", "TNEA_CUTOFF_MARK")

    assert config.version == 1
    assert config.methodology_version == "2026.1-provisional"
    assert config.system_code == "TNEA"
    assert config.metric_type == "TNEA_CUTOFF_MARK"
    assert config.thresholds == BandingThresholds(
        likely_margin=Decimal("5.0"),
        likely_earlier_tolerance=Decimal("2.0"),
        max_earlier_weak_years=0,
        possible_band=Decimal("5.0"),
        ambitious_limit=Decimal("15.0"),
        recency_weights=(Decimal("1.0"), Decimal("0.6"), Decimal("0.3")),
        volatility_threshold=Decimal("10.0"),
        minimum_years_for_likely=2,
    )


def test_lookup_is_case_insensitive() -> None:
    config = banding_for(" tnea ", "tnea_cutoff_mark")

    assert config.metric_type == "TNEA_CUTOFF_MARK"


def test_unknown_system_is_rejected() -> None:
    with pytest.raises(BandingConfigError, match="not found"):
        banding_for("JEE", "TNEA_CUTOFF_MARK")


def test_metric_mismatch_is_rejected() -> None:
    with pytest.raises(BandingConfigError, match="configures metric"):
        banding_for("TNEA", "JEE_MAIN_RANK")


def test_empty_codes_are_rejected() -> None:
    with pytest.raises(BandingConfigError, match="non-empty"):
        banding_for(" ", "TNEA_CUTOFF_MARK")


@pytest.mark.parametrize(
    "system_code",
    ["../tnea", "TNEA/../JEE", "tnea.json", "TNEA\\JEE", "TN EA", "TNEA*"],
)
def test_unsafe_system_codes_are_rejected_before_building_a_path(
    tmp_path: Path, system_code: str
) -> None:
    with pytest.raises(BandingConfigError, match="system_code must match"):
        banding_for(system_code, "TNEA_CUTOFF_MARK", directory=tmp_path)


@pytest.mark.parametrize("system_code", ["TNEA", "tnea-2026", "TNEA_UG"])
def test_safe_system_code_characters_are_accepted(tmp_path: Path, system_code: str) -> None:
    value = {**base_config(), "system_code": system_code}
    (tmp_path / f"{system_code.lower()}.json").write_text(json.dumps(value), encoding="utf-8")

    config = banding_for(system_code, "TNEA_CUTOFF_MARK", directory=tmp_path)

    assert config.system_code == system_code


def test_custom_directory_is_used(tmp_path: Path) -> None:
    write_config(tmp_path, base_config())

    config = banding_for("TNEA", "TNEA_CUTOFF_MARK", directory=tmp_path)

    assert config.methodology_version == "test.1"


def test_shipped_config_directory_is_in_app_config() -> None:
    assert BANDING_CONFIG_DIR.name == "banding"
    assert (BANDING_CONFIG_DIR / "tnea.json").is_file()


# --- parsing failures ----------------------------------------------------------


def test_missing_file_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(BandingConfigError, match="not found"):
        load_banding_config(tmp_path / "missing.json")


def test_malformed_json_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "tnea.json"
    path.write_text("{not json", encoding="utf-8")

    with pytest.raises(BandingConfigError, match="invalid JSON"):
        load_banding_config(path)


def test_top_level_must_be_an_object(tmp_path: Path) -> None:
    path = write_config(tmp_path, [1, 2, 3])

    with pytest.raises(BandingConfigError, match="JSON object"):
        load_banding_config(path)


@pytest.mark.parametrize(
    "missing",
    [
        "version",
        "methodology_version",
        "system_code",
        "metric_type",
        "likely_margin",
        "recency_weights",
        "minimum_years_for_likely",
    ],
)
def test_missing_fields_are_named(tmp_path: Path, missing: str) -> None:
    value = base_config()
    del value[missing]

    with pytest.raises(BandingConfigError, match=missing):
        load_banding_config(write_config(tmp_path, value))


def test_unknown_fields_are_rejected(tmp_path: Path) -> None:
    value = {**base_config(), "likely_margins": 5.0}

    with pytest.raises(BandingConfigError, match="likely_margins"):
        load_banding_config(write_config(tmp_path, value))


@pytest.mark.parametrize(
    "overrides",
    [
        {"likely_margin": -1},
        {"possible_band": -1},
        {"ambitious_limit": 1},
        {"recency_weights": []},
        {"recency_weights": [0.0, 0.0, 0.0]},
        {"max_earlier_weak_years": -1},
        {"minimum_years_for_likely": 0},
        {"volatility_threshold": -1},
        {"likely_margin": "five"},
        {"max_earlier_weak_years": 1.5},
        {"recency_weights": "all"},
    ],
)
def test_invalid_thresholds_are_rejected(tmp_path: Path, overrides: dict[str, Any]) -> None:
    value = {**base_config(), **overrides}

    with pytest.raises(BandingConfigError, match="invalid banding thresholds"):
        load_banding_config(write_config(tmp_path, value))


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"version": 0}, "version must be positive"),
        ({"version": "1"}, "version must be an integer"),
        ({"methodology_version": ""}, "methodology_version"),
        ({"system_code": " "}, "system_code"),
        ({"metric_type": ""}, "metric_type"),
    ],
)
def test_invalid_metadata_is_rejected(
    tmp_path: Path, overrides: dict[str, Any], message: str
) -> None:
    value = {**base_config(), **overrides}

    with pytest.raises(BandingConfigError, match=message):
        load_banding_config(write_config(tmp_path, value))


def test_config_is_immutable(tmp_path: Path) -> None:
    config: BandingConfig = load_banding_config(write_config(tmp_path, base_config()))

    with pytest.raises(AttributeError):
        config.version = 2  # type: ignore[misc]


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


def test_engine_package_imports_no_db_or_network_modules() -> None:
    assert app.engine.__file__ is not None
    package_dir = Path(app.engine.__file__).resolve().parent
    imported: set[str] = set()
    for path in package_dir.rglob("*.py"):
        imported |= _imported_modules(path)

    forbidden = sorted(
        module
        for module in imported
        if any(module == root or module.startswith(f"{root}.") for root in FORBIDDEN_IMPORT_ROOTS)
    )
    assert forbidden == []
