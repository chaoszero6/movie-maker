import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from moviemaker import config  # noqa: E402


@pytest.fixture(scope="session")
def object_info():
    return json.loads((ROOT / "tests" / "fixtures" / "object_info.json").read_text())


@pytest.fixture
def models():
    return config.default_models({})


@pytest.fixture
def render():
    return config.default_render()
