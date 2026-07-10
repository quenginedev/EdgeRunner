from __future__ import annotations

import os
from pathlib import Path

import yaml

_DEFAULT = Path(__file__).resolve().parents[2] / "config" / "default.yaml"


def load_config(path: str | Path | None = None) -> dict:
    p = Path(path or os.environ.get("EDGERUNNER_CONFIG", _DEFAULT))
    with open(p, encoding="utf-8") as f:
        return yaml.safe_load(f)
