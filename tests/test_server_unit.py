from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from typing import Any

import httpx2
import pytest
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
) -> server._HTTPResponse:
    response_headers: dict[str, str] = {}
    if raw is None:
        raw = json.dumps({"ok": True} if payload is None else payload, ensure_ascii=False).encode("utf-8")
        response_headers["content-type"] = "application/json; charset=utf-8"
    else:
        response_headers["content-type"] = "text/html; charset=utf-8"
    if headers:
        response_headers.update({key.lower(): value for key, value in headers.items()})
    return server._HTTPResponse(status, response_headers, raw)


class PostStub:
    def __init__(self, responses: list[server._HTTPResponse | BaseException] | None = None) -> None:
        self.responses = list(responses or [])
        self.calls: list[dict[str, Any]] = []

    async def __call__(
        self,
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any],
        deadline: float,
    ) -> server._HTTPResponse:
        self.calls.append({"url": url, "headers": headers, "json": payload, "deadline": deadline})
        if not self.responses:
            raise AssertionError(f"unexpected HTTP request to {url}")
        outcome = self.responses.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


def install_post(
    monkeypatch: pytest.MonkeyPatch,
    *responses: server._HTTPResponse | BaseException,
) -> PostStub:
    stub = PostStub(list(responses))
    monkeypatch.setattr(server, "_post_once", stub)
    return stub


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    recorded: list[float] = []

    async def fake_sleep(delay: float) -> None:
        recorded.append(delay)

    monkeypatch.setattr(server, "_sleep", fake_sleep)
    return recorded


def invoke_search(**overrides: Any) -> dict[str, Any]:
    # 保留旧用例的 raw 兼容断言；新默认 compact 见 test_search_format.py。
    arguments: dict[str, Any] = {"query": "hello", "count": 1, "response_format": "raw"}
    arguments.update(overrides)
    return asyncio.run(server.deepseek_search(**arguments))


def invoke_fetch(url: str) -> dict[str, Any]:
    return asyncio.run(server.deepseek_fetch(url))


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
            invoke_fetch("https://example.com")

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
    assert isinstance(call["deadline"], float)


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

    result = invoke_fetch(url)

    assert result == SUCCESS_FETCH
    assert len(stub.calls) == 1
    call = stub.calls[0]
    assert call["url"] == "https://api.deepseek.com/v1/tools/fetch"
    assert call["json"] == {"url": url}
    assert call["headers"]["Authorization"] == "Bearer unit-test-key"
    assert call["headers"]["Content-Type"] == "application/json"


@pytest.mark.parametrize("count", [0, 51, -1, 100])
def test_search_count_outside_documented_range_is_rejected(
    count: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    stub = install_post(monkeypatch)

    with pytest.raises(ToolError):
        invoke_search(count=count)

    assert stub.calls == []


def test_runtime_count_validation_rejects_bool_even_without_fastmcp(monkeypatch: pytest.MonkeyPatch) -> None:
    stub = install_post(monkeypatch)

    with pytest.raises(ToolError):
        invoke_search(count=True)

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
        invoke_fetch(url)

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

    assert invoke_fetch(url) == SUCCESS_FETCH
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


@pytest.mark.parametrize("exception_type", [httpx2.ConnectError, httpx2.ConnectTimeout])
def test_connection_failure_before_send_retries_then_succeeds(
    exception_type: type[httpx2.RequestError],
    monkeypatch: pytest.MonkeyPatch,
    sleeps: list[float],
) -> None:
    stub = install_post(
        monkeypatch,
        exception_type("temporary connection failure"),
        make_response(200, SUCCESS_SEARCH),
    )

    assert invoke_search() == SUCCESS_SEARCH
    assert len(stub.calls) == 2
    assert sleeps == [1.0]


def test_persistent_connect_error_stops_after_three_attempts(
    monkeypatch: pytest.MonkeyPatch, sleeps: list[float]
) -> None:
    stub = install_post(monkeypatch, *(httpx2.ConnectError("refused") for _ in range(3)))

    with pytest.raises(ToolError) as caught:
        invoke_search()

    message = str(caught.value)
    assert "ConnectError" in message
    assert "after 3 attempts" in message
    assert len(stub.calls) == 3
    assert sleeps == [1.0, 2.0]


@pytest.mark.parametrize(
    "exception",
    [
        httpx2.ReadTimeout("still slow"),
        httpx2.ReadError("connection lost while reading"),
        httpx2.WriteError("connection lost while writing"),
        httpx2.WriteTimeout("write stalled"),
        httpx2.RemoteProtocolError("connection closed before response"),
    ],
)
def test_ambiguous_transport_failure_is_not_retried(
    exception: httpx2.RequestError,
    monkeypatch: pytest.MonkeyPatch,
    sleeps: list[float],
) -> None:
    stub = install_post(monkeypatch, exception, make_response(200, SUCCESS_SEARCH))

    with pytest.raises(ToolError) as caught:
        invoke_search()

    message = str(caught.value)
    assert type(exception).__name__ in message
    assert "unconfirmed outcome" in message
    assert "Not retrying" in message
    assert len(stub.calls) == 1
    assert sleeps == []


def test_retry_wait_beyond_total_deadline_stops_without_sleep(
    monkeypatch: pytest.MonkeyPatch, sleeps: list[float]
) -> None:
    monkeypatch.setattr(server, "CALL_DEADLINE_SECONDS", 0.5)
    stub = install_post(
        monkeypatch,
        make_response(429, error_body("slow down", "rate_limit_error"), headers={"Retry-After": "1"}),
        make_response(200, SUCCESS_SEARCH),
    )

    with pytest.raises(ToolError) as caught:
        invoke_search()

    message = str(caught.value)
    assert "total deadline" in message
    assert "not retrying" in message
    assert len(stub.calls) == 1
    assert sleeps == []


def test_connect_error_that_cannot_fit_retry_waits_stops(
    monkeypatch: pytest.MonkeyPatch, sleeps: list[float]
) -> None:
    monkeypatch.setattr(server, "CALL_DEADLINE_SECONDS", 0.2)
    stub = install_post(monkeypatch, httpx2.ConnectError("refused"), make_response(200, SUCCESS_SEARCH))

    with pytest.raises(ToolError) as caught:
        invoke_search()

    assert "total deadline" in str(caught.value)
    assert len(stub.calls) == 1
    assert sleeps == []


def test_non_json_502_response_is_sanitized_after_retries(
    monkeypatch: pytest.MonkeyPatch, sleeps: list[float]
) -> None:
    html = b"<html><body>bad gateway secret-marker</body></html>"
    stub = install_post(monkeypatch, *(make_response(502, raw=html) for _ in range(3)))

    with pytest.raises(ToolError) as caught:
        invoke_fetch("https://example.com")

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


def test_default_global_rate_limit_is_100_calls_per_60_seconds() -> None:
    assert server.RATE_LIMIT_MAX_CALLS == 100
    assert server.RATE_LIMIT_WINDOW_SECONDS == 60.0
    assert server.MAX_CONCURRENT_REQUESTS == 8
    assert server.CALL_DEADLINE_SECONDS == 120.0
    assert server.MAX_RESPONSE_BYTES == 16 * 1024 * 1024


def test_sliding_window_rate_limiter_rejects_and_recovers_exactly() -> None:
    now = [0.0]
    limiter = server.SlidingWindowRateLimiter(2, 10.0, clock=lambda: now[0])

    assert limiter.try_acquire() == (True, 0.0)
    now[0] = 1.0
    assert limiter.try_acquire() == (True, 0.0)
    now[0] = 2.0
    allowed, retry_after = limiter.try_acquire()
    assert allowed is False
    assert retry_after == pytest.approx(8.0)
    now[0] = 10.0
    assert limiter.try_acquire() == (True, 0.0)


def test_in_flight_limiter_rejects_instead_of_queueing() -> None:
    limiter = server.InFlightLimiter(1)

    assert limiter.try_enter() is True
    assert limiter.try_enter() is False
    limiter.leave()
    assert limiter.try_enter() is True
    limiter.leave()


def test_raw_response_limiter_stops_before_yielding_oversized_raw_chunk_and_closes() -> None:
    class TrackingStream(httpx2.AsyncByteStream):
        def __init__(self) -> None:
            self.pulled: list[bytes] = []
            self.close_count = 0

        async def __aiter__(self):
            for chunk in (b"aaaa", b"bbbb", b"cccc", b"dddd"):
                self.pulled.append(chunk)
                yield chunk

        async def aclose(self) -> None:
            self.close_count += 1

    async def scenario() -> tuple[list[bytes], TrackingStream]:
        stream = TrackingStream()
        limiter = server._RawResponseLimiter(stream, max_bytes=8)
        received: list[bytes] = []
        with pytest.raises(server._ResponseTooLarge):
            async for chunk in limiter:
                received.append(chunk)
        await limiter.aclose()
        return received, stream

    received, stream = asyncio.run(scenario())

    assert received == [b"aaaa", b"bbbb"]
    assert stream.pulled == [b"aaaa", b"bbbb", b"cccc"]
    assert stream.close_count == 1
