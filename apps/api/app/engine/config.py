"""Load versioned banding configuration from ``app/config/banding``.

Each file is one admission system and metric type. The file name is the
lower-case system code (``tnea.json``); its ``system_code`` and ``metric_type``
fields are checked against the request. Thresholds are validated by
:class:`~app.engine.banding.BandingThresholds`, so a malformed file fails
loudly instead of falling back to defaults.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.engine.banding import BandingThresholds

BANDING_CONFIG_DIR = Path(__file__).resolve().parent.parent / "config" / "banding"

#: A system code becomes a file name, so it must not contain path syntax.
_SYSTEM_CODE = re.compile(r"[a-z0-9_-]+")

_META_FIELDS = ("version", "methodology_version", "system_code", "metric_type")
_THRESHOLD_FIELDS = (
    "likely_margin",
    "likely_earlier_tolerance",
    "max_earlier_weak_years",
    "possible_band",
    "ambitious_limit",
    "recency_weights",
    "volatility_threshold",
    "minimum_years_for_likely",
)
_REQUIRED_FIELDS = (*_META_FIELDS, *_THRESHOLD_FIELDS)


class BandingConfigError(ValueError):
    """A banding configuration file is missing, malformed or inconsistent."""


@dataclass(frozen=True)
class BandingConfig:
    """One versioned banding configuration: metadata plus thresholds."""

    version: int
    methodology_version: str
    system_code: str
    metric_type: str
    thresholds: BandingThresholds

    def __post_init__(self) -> None:
        if isinstance(self.version, bool) or not isinstance(self.version, int):
            raise BandingConfigError(f"version must be an integer, got {self.version!r}.")
        if self.version <= 0:
            raise BandingConfigError(f"version must be positive, got {self.version}.")
        for field in ("methodology_version", "system_code", "metric_type"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise BandingConfigError(f"{field} must be a non-empty string.")


def load_banding_config(path: Path) -> BandingConfig:
    """Read and validate one banding configuration file."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise BandingConfigError(f"Banding config file not found: {path}") from None
    try:
        raw: Any = json.loads(text)
    except json.JSONDecodeError as exc:
        raise BandingConfigError(f"{path}: invalid JSON ({exc})") from exc
    if not isinstance(raw, dict):
        raise BandingConfigError(f"{path}: the top level must be a JSON object.")

    missing = [field for field in _REQUIRED_FIELDS if field not in raw]
    if missing:
        raise BandingConfigError(f"{path}: missing required field(s): {', '.join(missing)}.")
    unknown = sorted(str(field) for field in raw if field not in _REQUIRED_FIELDS)
    if unknown:
        raise BandingConfigError(f"{path}: unknown field(s): {', '.join(unknown)}.")

    try:
        thresholds = BandingThresholds(
            likely_margin=raw["likely_margin"],
            likely_earlier_tolerance=raw["likely_earlier_tolerance"],
            max_earlier_weak_years=raw["max_earlier_weak_years"],
            possible_band=raw["possible_band"],
            ambitious_limit=raw["ambitious_limit"],
            recency_weights=raw["recency_weights"],
            volatility_threshold=raw["volatility_threshold"],
            minimum_years_for_likely=raw["minimum_years_for_likely"],
        )
    except ValueError as exc:
        raise BandingConfigError(f"{path}: invalid banding thresholds ({exc})") from exc

    return BandingConfig(
        version=raw["version"],
        methodology_version=raw["methodology_version"],
        system_code=raw["system_code"],
        metric_type=raw["metric_type"],
        thresholds=thresholds,
    )


def banding_for(
    system_code: str,
    metric_type: str,
    *,
    directory: Path | None = None,
) -> BandingConfig:
    """Load the configuration for ``system_code`` / ``metric_type``.

    ``directory`` defaults to the shipped ``app/config/banding``; tests
    may point it elsewhere. Codes are matched case-insensitively after
    stripping whitespace. The lower-cased system code must match
    ``^[a-z0-9_-]+$`` because it becomes the configuration file name.
    """
    system = system_code.strip()
    metric = metric_type.strip()
    if not system or not metric:
        raise BandingConfigError("system_code and metric_type must be non-empty.")
    file_stem = system.lower()
    if _SYSTEM_CODE.fullmatch(file_stem) is None:
        raise BandingConfigError(
            f"system_code must match ^[a-z0-9_-]+$ (case-insensitive), got {system!r}."
        )
    base = BANDING_CONFIG_DIR if directory is None else directory
    config = load_banding_config(base / f"{file_stem}.json")
    if config.system_code.strip().upper() != system.upper():
        raise BandingConfigError(
            f"{base / f'{file_stem}.json'}: configures system "
            f"{config.system_code!r}, not {system!r}."
        )
    if config.metric_type.strip().upper() != metric.upper():
        raise BandingConfigError(
            f"{base / f'{file_stem}.json'}: configures metric "
            f"{config.metric_type!r}, not {metric!r}."
        )
    return config
