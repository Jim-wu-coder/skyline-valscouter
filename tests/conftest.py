"""Shared pytest fixtures and path configuration for SkyLine ValScouter tests."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture(scope="session")
def grid_data_dir() -> Path | None:
    env_dir = os.environ.get("STL_DATA_DIR")
    candidates = []
    if env_dir:
        candidates.append(Path(env_dir))
    candidates.append(REPO_ROOT.parent / "grid_data_do_not_commit" / "stl-hackathon-2026-grid-starter")
    candidates.append(REPO_ROOT.parent / "stl-hackathon-2026-grid-starter")
    for c in candidates:
        if (c / "meta" / "games.csv").exists():
            return c
    return None
