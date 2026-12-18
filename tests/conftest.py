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


@pytest.fixture(autouse=True)
def _no_dashboard_token(monkeypatch):
    """The real data/settings.json may set a dashboard token; API tests must not need it."""
    real = config.load

    def load(*a, **k):
        s = real(*a, **k)
        s["dashboard"]["token"] = ""
        return s
    monkeypatch.setattr(config, "load", load)


@pytest.fixture(autouse=True)
def _no_browser_container(monkeypatch):
    """Tests must never start or stop the real browser container."""
    from channel import browser
    monkeypatch.setattr(browser, "start_if_stopped", lambda *a, **k: False)
    monkeypatch.setattr(browser, "stop_container", lambda: None)
