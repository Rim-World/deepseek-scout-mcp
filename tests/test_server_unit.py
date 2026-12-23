from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from typing import Any

import pytest
import requests
from fastmcp.exceptions import ToolError

from deepseek_scout_mcp import server


SUCCESS_SEARCH: dict[str, Any] = {
    "results": [],
    "type": "text",
    "date": "2026-12-21T00:00:00+08:00",
    "extra_top_level": True,
}
SUCCESS_FETCH: dict[str, Any] = {
    "title": "Example",
    "content": "# Example",
    "extra_top_level": 1,
}
EXPECTED_TIMEOUT = (10.0, 60.0)


def error_body(
    message: str = "request was rejected",
    error_type: str = "invalid_request_error",
    code: str | None = None,
) -> dict[str, Any]:
    return {
        "error": {
            "message": message,
            "type": error_type,
            "param": None,
            "code": code if code is not None else error_type,
        }
    }


def make_response(
    status: int = 200,
    payload: Any = None,
    *,
    raw: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> requests.Response:
    response = requests.Response()
    response.status_code = status
    response.url = "https://api.deepseek.com/v1/tools/test"
    if raw is None:
        raw = json.dumps({"ok": True} if payload is None else payload, ensure_ascii=False).encode("utf-8")
        response.headers["Content-Type"] = "application/json; charset=utf-8"
    else:
        response.headers["Content-Type"] = "text/html; charset=utf-8"
    if headers:
        response.headers.update(headers)
    response._content = raw
    response.encoding = "utf-8"
    return response


class PostStub:
    def __init__(self, responses: list[requests.Response | BaseException] | None = None) -> None:
        self.responses = list(responses or [])
        self.calls: list[dict[str, Any]] = []

    def __call__(self, url: str, **kwargs: Any) -> requests.Response:
        self.calls.append({"url": url, **kwargs})
        if not self.responses:
            raise AssertionError(f"unexpected HTTP request to {url}")
        outcome = self.responses.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


def install_post(monkeypatch: pytest.MonkeyPatch, *responses: requests.Response | BaseException) -> PostStub:
    stub = PostStub(list(responses))
    monkeypatch.setattr(server.requests, "post", stub)
    return stub


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    recorded: list[float] = []
    monkeypatch.setattr(time, "sleep", recorded.append)
    return recorded


def invoke_search(**overrides: Any) -> dict[str, Any]:
    arguments: dict[str, Any] = {"query": "hello", "count": 1}
    arguments.update(overrides)
    return server.deepseek_search(**arguments)


@pytest.mark.parametrize("operation", ["search", "fetch"])
def test_missing_api_key_returns_tool_error_before_http(
    operation: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    stub = install_post(monkeypatch, make_response(401, error_body("authentication failed")))

    with pytest.raises(ToolError) as caught:
        if operation == "search":
            invoke_search()
        else:
            server.deepseek_fetch("https://example.com")

    assert "DEEPSEEK_API_KEY" in str(caught.value)
    assert stub.calls == []


@pytest.mark.parametrize("blank", ["", "   ", "\t\n"])
def test_blank_api_key_returns_tool_error_before_http(
    blank: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", blank)
    stub = install_post(monkeypatch, make_response(401, error_body("authentication failed")))

    with pytest.raises(ToolError) as caught:
        invoke_search()

    assert "DEEPSEEK_API_KEY" in str(caught.value)
    assert stub.calls == []


def test_api_key_is_trimmed_and_never_added_to_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "  unit-key-with-space  ")
    stub = install_post(monkeypatch, make_response(200, SUCCESS_SEARCH))

    assert invoke_search() == SUCCESS_SEARCH

    call = stub.calls[0]
    assert call["headers"]["Authorization"] == "Bearer unit-key-with-space"
    assert call["headers"]["Content-Type"] == "application/json"
    assert "unit-key-with-space" not in json.dumps(call["json"], ensure_ascii=False)


def test_successful_search_request_contract_and_passthrough(monkeypatch: pytest.MonkeyPatch) -> None:
    stub = install_post(monkeypatch, make_response(200, SUCCESS_SEARCH))

    result = invoke_search(
        query="DeepSeek 文档",
        count=2,
        ori_question="原始问题",
        localization="203.0.113.7",
        need_content=True,
    )

    assert result == SUCCESS_SEARCH
    assert len(stub.calls) == 1
    call = stub.calls[0]
    assert call["url"] == "https://api.deepseek.com/v1/tools/search"
    assert call["headers"] == {
        "Authorization": "Bearer unit-test-key",
        "Content-Type": "application/json",
    }
    assert call["json"] == {
        "query": "DeepSeek 文档",
        "count": 2,
        "need_content": True,
        "ori_question": "原始问题",
        "localization": "203.0.113.7",
    }
    assert call["timeout"] == EXPECTED_TIMEOUT
    assert call["allow_redirects"] is False


def test_search_omits_empty_optional_fields_and_keeps_query_unchanged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub = install_post(monkeypatch, make_response(200, SUCCESS_SEARCH))

    invoke_search(query="  a query  ", ori_question="", localization="", need_content=False)

    assert stub.calls[0]["json"] == {
        "query": "  a query  ",
        "count": 1,
        "need_content": False,
    }


def test_successful_fetch_request_contract_and_passthrough(monkeypatch: pytest.MonkeyPatch) -> None:
    stub = install_post(monkeypatch, make_response(200, SUCCESS_FETCH))
    url = "https://example.com/articles/one?q=%E6%B5%8B%E8%AF%95#part"

    result = server.deepseek_fetch(url)

    assert result == SUCCESS_FETCH
    assert len(stub.calls) == 1
    call = stub.calls[0]
    assert call["url"] == "https://api.deepseek.com/v1/tools/fetch"
    assert call["json"] == {"url": url}
    assert call["headers"] == {
        "Authorization": "Bearer unit-test-key",
        "Content-Type": "application/json",
    }
    assert call["timeout"] == EXPECTED_TIMEOUT
    assert call["allow_redirects"] is False


@pytest.mark.parametrize("count", [0, 51, -1, 100])
def test_search_count_outside_documented_range_is_rejected(
    count: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    stub = install_post(monkeypatch)

    with pytest.raises(ToolError):
        invoke_search(count=count)

    assert stub.calls == []


@pytest.mark.parametrize("query", ["", " ", "   \t\n", "x" * 10001])
def test_invalid_query_is_rejected_locally(query: str, monkeypatch: pytest.MonkeyPatch) -> None:
    stub = install_post(monkeypatch)

    with pytest.raises(ToolError):
        invoke_search(query=query)

    assert stub.calls == []


@pytest.mark.parametrize("query", ["a", "  a query  ", "x" * 10000])
def test_valid_query_boundaries_are_forwarded(query: str, monkeypatch: pytest.MonkeyPatch) -> None:
    stub = install_post(monkeypatch, make_response(200, SUCCESS_SEARCH))

    assert invoke_search(query=query) == SUCCESS_SEARCH
    assert stub.calls[0]["json"]["query"] == query


def test_ori_question_over_10000_characters_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    stub = install_post(monkeypatch)

    with pytest.raises(ToolError):
        invoke_search(ori_question="x" * 10001)

    assert stub.calls == []


def test_ori_question_at_10000_characters_is_forwarded(monkeypatch: pytest.MonkeyPatch) -> None:
    stub = install_post(monkeypatch, make_response(200, SUCCESS_SEARCH))
    question = "q" * 10000

    invoke_search(ori_question=question)

    assert stub.calls[0]["json"]["ori_question"] == question


@pytest.mark.parametrize(
    "url",
    [
        "",
        "   ",
        "ftp://example.com/file",
        "file:///C:/Windows/win.ini",
        "/relative/path",
        "https:///missing-host",
        "https://user:secret@example.com/path",
        "https://user@example.com/path",
        "https://example.com/a b",
        " https://example.com/",
        "https://example.com/\nnext",
        "https://example.com:not-a-port/path",
        "https://example.com/" + "a" * 8192,
    ],
)
def test_invalid_fetch_url_is_rejected_without_echoing_credentials(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    stub = install_post(monkeypatch)

    with pytest.raises(ToolError) as caught:
        server.deepseek_fetch(url)

    assert stub.calls == []
    if "secret" in url:
        assert "secret" not in str(caught.value)


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com",
        "https://EXAMPLE.com:443/path?q=1#fragment",
        "http://localhost:8080/path",
        "https://[::1]/path",
        "https://example.com/" + "a" * (8192 - len("https://example.com/")),
    ],
)
def test_valid_fetch_url_boundaries_are_forwarded_unchanged(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    stub = install_post(monkeypatch, make_response(200, SUCCESS_FETCH))

    assert server.deepseek_fetch(url) == SUCCESS_FETCH
    assert stub.calls[0]["json"] == {"url": url}


@pytest.mark.parametrize("status", [302, 400, 401, 402, 403, 404, 413])
def test_non_retryable_http_status_returns_tool_error_once(
    status: int, monkeypatch: pytest.MonkeyPatch, sleeps: list[float]
) -> None:
    stub = install_post(
        monkeypatch,
        make_response(status, error_body(f"denied with {status}", "invalid_request_error")),
    )

    with pytest.raises(ToolError) as caught:
        invoke_search()

    message = str(caught.value)
    assert f"HTTP {status}" in message
    assert "denied with" in message
    assert "invalid_request_error" in message
    assert "attempt 1/3" in message
    assert len(stub.calls) == 1
    assert sleeps == []


@pytest.mark.parametrize("status", [408, 429, 500, 502, 503, 599])
def test_retryable_http_status_retries_then_returns_success(
    status: int, monkeypatch: pytest.MonkeyPatch, sleeps: list[float]
) -> None:
    stub = install_post(
        monkeypatch,
        make_response(status, error_body("temporary failure", "server_error")),
        make_response(200, SUCCESS_SEARCH),
    )

    assert invoke_search() == SUCCESS_SEARCH

    assert len(stub.calls) == 2
    assert sleeps == [1.0]


def test_persistent_http_500_has_three_attempts_and_explicit_error(
    monkeypatch: pytest.MonkeyPatch, sleeps: list[float]
) -> None:
    stub = install_post(
        monkeypatch,
        *(make_response(500, error_body("still broken", "server_error")) for _ in range(3)),
    )

    with pytest.raises(ToolError) as caught:
        invoke_search()

    message = str(caught.value)
    assert "HTTP 500" in message
    assert "still broken" in message
    assert "attempt 3/3" in message
    assert len(stub.calls) == 3
    assert sleeps == [1.0, 2.0]


@pytest.mark.parametrize("exception_type", [requests.Timeout, requests.ConnectionError])
def test_transport_exception_retries_then_succeeds(
    exception_type: type[requests.RequestException],
    monkeypatch: pytest.MonkeyPatch,
    sleeps: list[float],
) -> None:
    stub = install_post(
        monkeypatch,
        exception_type("temporary transport failure"),
        make_response(200, SUCCESS_SEARCH),
    )

    assert invoke_search() == SUCCESS_SEARCH
    assert len(stub.calls) == 2
    assert sleeps == [1.0]


def test_persistent_timeout_returns_tool_error_after_three_attempts(
    monkeypatch: pytest.MonkeyPatch, sleeps: list[float]
) -> None:
    stub = install_post(
        monkeypatch,
        *(requests.Timeout("still slow") for _ in range(3)),
    )

    with pytest.raises(ToolError) as caught:
        invoke_search()

    message = str(caught.value)
    assert "Timeout" in message
    assert "after 3 attempts" in message
    assert len(stub.calls) == 3
    assert sleeps == [1.0, 2.0]


def test_non_json_502_response_is_sanitized_after_retries(
    monkeypatch: pytest.MonkeyPatch, sleeps: list[float]
) -> None:
    html = b"<html><body>bad gateway secret-marker</body></html>"
    stub = install_post(
        monkeypatch,
        *(make_response(502, raw=html) for _ in range(3)),
    )

    with pytest.raises(ToolError) as caught:
        server.deepseek_fetch("https://example.com")

    message = str(caught.value)
    assert "HTTP 502" in message
    assert "not valid JSON" in message
    assert "secret-marker" not in message
    assert "attempt 3/3" in message
    assert len(stub.calls) == 3
    assert sleeps == [1.0, 2.0]


def test_non_json_success_response_returns_tool_error_once(
    monkeypatch: pytest.MonkeyPatch, sleeps: list[float]
) -> None:
    stub = install_post(monkeypatch, make_response(200, raw=b"<html>not json</html>"))

    with pytest.raises(ToolError) as caught:
        invoke_search()

    message = str(caught.value)
    assert "HTTP 200" in message
    assert "not valid JSON" in message
    assert len(stub.calls) == 1
    assert sleeps == []


@pytest.mark.parametrize("payload", [[], ["result"], "text", 7, None])
def test_non_object_success_response_returns_tool_error(
    payload: Any, monkeypatch: pytest.MonkeyPatch, sleeps: list[float]
) -> None:
    # None means a literal JSON null response, not the helper's default success payload.
    response = make_response(200, raw=json.dumps(payload).encode("utf-8"))
    stub = install_post(monkeypatch, response)

    with pytest.raises(ToolError) as caught:
        invoke_search()

    assert "JSON object" in str(caught.value)
    assert len(stub.calls) == 1
    assert sleeps == []


def test_upstream_error_summary_is_bounded_and_has_request_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub = install_post(
        monkeypatch,
        make_response(
            400,
            error_body("detail-" + "x" * 1000, "bad_request", "bad_parameter"),
            headers={"X-Request-Id": "req_abc123"},
        ),
    )

    with pytest.raises(ToolError) as caught:
        invoke_search()

    message = str(caught.value)
    assert "HTTP 400" in message
    assert "bad_request" in message
    assert "bad_parameter" in message
    assert "req_abc123" in message
    assert len(message) < 800
    assert "x" * 500 not in message
    assert len(stub.calls) == 1


def test_retry_after_integer_seconds_is_honored(
    monkeypatch: pytest.MonkeyPatch, sleeps: list[float]
) -> None:
    stub = install_post(
        monkeypatch,
        make_response(429, error_body("slow down", "rate_limit_error"), headers={"Retry-After": "5"}),
        make_response(200, SUCCESS_SEARCH),
    )

    assert invoke_search() == SUCCESS_SEARCH
    assert len(stub.calls) == 2
    assert sleeps == [5.0]


def test_retry_after_http_date_is_honored(
    monkeypatch: pytest.MonkeyPatch, sleeps: list[float]
) -> None:
    retry_at = datetime.now(timezone.utc) + timedelta(seconds=12)
    stub = install_post(
        monkeypatch,
        make_response(
            429,
            error_body("slow down", "rate_limit_error"),
            headers={"Retry-After": format_datetime(retry_at, usegmt=True)},
        ),
        make_response(200, SUCCESS_SEARCH),
    )

    assert invoke_search() == SUCCESS_SEARCH
    assert len(stub.calls) == 2
    assert len(sleeps) == 1
    assert 4.0 <= sleeps[0] <= 13.0


def test_retry_after_over_limit_stops_immediately(
    monkeypatch: pytest.MonkeyPatch, sleeps: list[float]
) -> None:
    stub = install_post(
        monkeypatch,
        make_response(429, error_body("slow down", "rate_limit_error"), headers={"Retry-After": "45"}),
        make_response(200, SUCCESS_SEARCH),
    )

    with pytest.raises(ToolError) as caught:
        invoke_search()

    message = str(caught.value)
    assert "HTTP 429" in message
    assert "Retry-After" in message
    assert "30" in message
    assert len(stub.calls) == 1
    assert sleeps == []


def test_retry_after_over_limit_on_final_attempt_also_explains_limit(
    monkeypatch: pytest.MonkeyPatch, sleeps: list[float]
) -> None:
    stub = install_post(
        monkeypatch,
        make_response(429, error_body("first wait", "rate_limit_error"), headers={"Retry-After": "0"}),
        make_response(429, error_body("second wait", "rate_limit_error"), headers={"Retry-After": "0"}),
        make_response(429, error_body("last wait", "rate_limit_error"), headers={"Retry-After": "45"}),
    )

    with pytest.raises(ToolError) as caught:
        invoke_search()

    message = str(caught.value)
    assert "HTTP 429" in message
    assert "Retry-After" in message
    assert "30" in message
    assert "attempt 3/3" in message
    assert len(stub.calls) == 3
    assert sleeps == [0.0, 0.0]


def test_invalid_retry_after_uses_exponential_backoff(
    monkeypatch: pytest.MonkeyPatch, sleeps: list[float]
) -> None:
    stub = install_post(
        monkeypatch,
        make_response(429, error_body("slow down", "rate_limit_error"), headers={"Retry-After": "later"}),
        make_response(200, SUCCESS_SEARCH),
    )

    assert invoke_search() == SUCCESS_SEARCH
    assert len(stub.calls) == 2
    assert sleeps == [1.0]


def test_zero_retry_after_is_respected(monkeypatch: pytest.MonkeyPatch, sleeps: list[float]) -> None:
    stub = install_post(
        monkeypatch,
        make_response(429, error_body("try now", "rate_limit_error"), headers={"Retry-After": "0"}),
        make_response(200, SUCCESS_SEARCH),
    )

    assert invoke_search() == SUCCESS_SEARCH
    assert len(stub.calls) == 2
    assert sleeps == [0.0]
