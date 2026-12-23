from __future__ import annotations

import sys
from pathlib import Path

import pytest
import requests


SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


@pytest.fixture(autouse=True)
def block_real_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Prevent an accidental outbound request during the offline test suite."""

    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("tests must not call the real network")

    monkeypatch.setattr(requests.sessions.Session, "request", forbidden)


@pytest.fixture(autouse=True)
def fake_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "unit-test-key")
