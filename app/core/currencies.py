"""Pinned ISO 4217 monetary codes; no runtime lookup or implicit FX."""

import json
from pathlib import Path

CATALOG = json.loads(Path(__file__).with_suffix(".json").read_text())
CURRENCY_VERSION = CATALOG["version"]
MINOR_UNITS: dict[str, int] = CATALOG["minor_units"]


def validate_currency(value: str) -> str:
    if value not in MINOR_UNITS:
        raise ValueError(
            "Use a supported ISO 4217 currency with defined minor units; no FX conversion"
        )
    return value
