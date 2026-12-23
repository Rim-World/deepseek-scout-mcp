from __future__ import annotations

import sys
from pathlib import Path

import httpx2
import pytest


SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


@pytest.fixture(autouse=True)
def block_real_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Prevent an accidental outbound request during the offline test suite."""

    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("tests must not call the real network")

    async def forbidden_async(*args: object, **kwargs: object) -> None:
        raise AssertionError("tests must not call the real network")

    monkeypatch.setattr(httpx2.AsyncClient, "send", forbidden_async)


@pytest.fixture(autouse=True)
def fake_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "unit-test-key")
