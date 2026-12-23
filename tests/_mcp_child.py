"""Test-only launcher for a real stdio server with a local fake upstream."""

from __future__ import annotations

import os

from deepseek_scout_mcp import server


def _set_number(env_name: str, attribute: str, cast: type[int] | type[float]) -> None:
    value = os.environ.get(env_name)
    if value is not None:
        setattr(server, attribute, cast(value))


base_url = os.environ.get("SCOUT_TEST_BASE_URL")
if base_url:
    server.DEEPSEEK_BASE_URL = base_url

_set_number("SCOUT_TEST_CONNECT_TIMEOUT", "CONNECT_TIMEOUT_SECONDS", float)
_set_number("SCOUT_TEST_READ_TIMEOUT", "READ_TIMEOUT_SECONDS", float)
_set_number("SCOUT_TEST_MAX_ATTEMPTS", "MAX_ATTEMPTS", int)
_set_number("SCOUT_TEST_RETRY_BASE_DELAY", "RETRY_BASE_DELAY_SECONDS", float)
_set_number("SCOUT_TEST_MAX_RETRY_DELAY", "MAX_RETRY_DELAY_SECONDS", float)

server.run()
