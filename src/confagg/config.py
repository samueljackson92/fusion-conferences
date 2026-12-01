"""Load the series registry and the manual overrides."""

from __future__ import annotations

from pathlib import Path

import yaml

from confagg.models import Override, Series

ROOT = Path(__file__).resolve().parents[2]
REGISTRY_PATH = ROOT / "conferences.yaml"
OVERRIDES_PATH = ROOT / "data" / "overrides.yaml"
EDITIONS_PATH = ROOT / "data" / "editions.json"
STATE_PATH = ROOT / "data" / "state.json"
SITE_DIR = ROOT / "_site"


def load_series(path: Path = REGISTRY_PATH) -> list[Series]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    series = [Series.model_validate(item) for item in raw.get("series", [])]
    keys = [s.key for s in series]
    dupes = {k for k in keys if keys.count(k) > 1}
    if dupes:
        raise ValueError(f"Duplicate series keys in {path}: {sorted(dupes)}")
    return series


def load_overrides(path: Path = OVERRIDES_PATH) -> list[Override]:
    if not path.exists():
        return []
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return [Override.model_validate(item) for item in raw.get("editions", [])]
