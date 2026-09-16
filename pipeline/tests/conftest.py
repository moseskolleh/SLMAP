"""Shared fixtures. `pythonpath = ["pipeline"]` in pyproject.toml is what lets
these tests `import config` the same way the scripts do."""
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
DOCS = ROOT / "docs" / "methods"


@pytest.fixture(scope="session")
def root() -> Path:
    return ROOT


@pytest.fixture(scope="session")
def manifest() -> dict:
    return json.loads((DATA / "manifest.json").read_text())


@pytest.fixture(scope="session")
def schema() -> dict:
    return json.loads((DATA / "manifest.schema.json").read_text())
