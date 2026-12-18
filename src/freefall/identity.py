"""Alberuni product identity, data paths and environment compatibility.

Alberuni is an open-core MIT fork of Freefall maintained by Achanent Private
Limited. User-facing names, files and environment variables use the Alberuni
brand. Legacy Freefall names stay accepted as a fallback so existing installs
keep their keys, config and data after an upgrade.
"""

from __future__ import annotations

import os
from pathlib import Path

PRODUCT_NAME = "Alberuni"
COMPANY_NAME = "Achanent Private Limited"
REPO_SLUG = "Azaucifer/alberuni"
BUNDLE_ID = "ai.alberuni.app"

ENV_PREFIX = "ALBERUNI_"
LEGACY_ENV_PREFIX = "FREEFALL_"

DATA_DIR_NAME = ".alberuni"
LEGACY_DATA_DIR_NAME = ".freefall"
MODELS_DIR_NAME = "models"
CONFIG_DIR_NAME = "alberuni"
LEGACY_CONFIG_DIR_NAME = "freefall"


def env_names(suffix: str) -> tuple[str, str]:
    """Preferred Alberuni env var name and its legacy Freefall alias."""
    return ENV_PREFIX + suffix, LEGACY_ENV_PREFIX + suffix


def env_get(suffix: str, default: str | None = None, environ: dict | None = None) -> str | None:
    """Read an env var by suffix: ALBERUNI_<suffix>, then FREEFALL_<suffix>."""
    env = os.environ if environ is None else environ
    for name in env_names(suffix):
        value = env.get(name)
        if value is not None:
            return value
    return default


def default_data_dir(home: str | Path | None = None) -> Path:
    """The brain's data folder: ~/.alberuni, or the legacy ~/.freefall when it exists.

    A fresh install uses ~/.alberuni. An existing ~/.freefall is kept in place
    so tasks, notes and downloaded models survive the rebrand. Set
    ALBERUNI_DATA_DIR (or the legacy FREEFALL_DATA_DIR) to choose another path.
    """
    base = Path(home).expanduser() if home is not None else Path.home()
    new = base / DATA_DIR_NAME
    legacy = base / LEGACY_DATA_DIR_NAME
    if new.exists():
        return new
    if legacy.exists():
        return legacy
    return new


def models_dir(home: str | Path | None = None) -> Path:
    """Where downloaded local speech models live."""
    return default_data_dir(home) / MODELS_DIR_NAME
