from __future__ import annotations

import gzip
import json
import time
from typing import Any

import pytest

from mcp_harness import McpStdioClient, StubReply, tool_result, tool_text
from mcp_harness import _FakeUpstream as FakeUpstream
from mcp_harness import error_payload as upstream_error


SUCCESS_SEARCH: dict[str, Any] = {
    "results": [],
    "type": "text",
    "date": "2026-12-21T00:00:00+08:00",
    "extra_top_level": True,
}
SUCCESS_FETCH: dict[str, Any] = {"title": "Example", "content": "# Example"}
SUCCESS_IMAGE: dict[str, Any] = {"results": [], "type": "text_to_image"}


def failing_500(message: str = "temporary failure") -> StubReply:
    return StubReply(
        500,
        upstream_error(message, "server_error"),
        headers={"Retry-After": "0.25"},
    )


def test_stdio_cancelled_call_stops_retries_and_server_stays_responsive() -> None:
    with FakeUpstream() as upstream, McpStdioClient(upstream.base_url) as client:
        client.initialize()
        upstream.enqueue(
            StubReply(
                500,
                upstream_error("temporary failure", "server_error"),
                headers={"Retry-After": "0.25"},
                delay=0.15,
            ),
            failing_500("second attempt"),
            failing_500("third attempt"),
        )

        request_id = client.begin_request(
            "tools/call",
            {"name": "deepseek_search", "arguments": {"query": "cancel me", "count": 1}},
        )
        upstream.wait_for_requests(1)
        client.cancel(request_id)
        time.sleep(1.2)

        assert len(upstream.requests) == 1
        ping = client.request("ping", {}, timeout=3)
        assert "result" in ping


def test_stdio_closed_stdin_cancels_in_flight_retry() -> None:
    with FakeUpstream() as upstream:
        upstream.enqueue(
            StubReply(
                500,
                upstream_error("temporary failure", "server_error"),
                headers={"Retry-After": "0.25"},
                delay=0.15,
            ),
            failing_500("second attempt"),
            failing_500("third attempt"),
        )
        client = McpStdioClient(upstream.base_url)
        try:
            client.initialize()
            client.begin_request(
                "tools/call",
                {"name": "deepseek_search", "arguments": {"query": "disconnect me", "count": 1}},
            )
            upstream.wait_for_requests(1)
            client.close_stdin()
            time.sleep(1.2)
            assert len(upstream.requests) == 1
            assert client.wait_for_exit(timeout=3) == 0
        finally:
            client.close()


def test_stdio_total_deadline_stops_slow_streaming_response() -> None:
    payload = json.dumps(SUCCESS_SEARCH, ensure_ascii=False).encode("utf-8")
    chunks = tuple(payload[index : index + 8] for index in range(0, len(payload), 8))
    with FakeUpstream() as upstream:
        # The complete trickle would take about 3.6 s. Leave ample separation
        # between that and the 0.35 s call deadline so subprocess/IPC jitter
        # cannot turn a passing deadline check into a timing flake.
        upstream.enqueue(StubReply(200, raw=b"", chunks=chunks, chunk_delay=0.30))
        with McpStdioClient(
            upstream.base_url,
            extra_env={
                "SCOUT_TEST_CALL_DEADLINE": "0.35",
                "SCOUT_TEST_READ_TIMEOUT": "2",
            },
        ) as client:
            client.initialize()
            started = time.monotonic()
            response = client.call_tool("deepseek_search", {"query": "slow trickle"})
            elapsed = time.monotonic() - started
            result = tool_result(response)
            assert result.get("isError") is True
            assert "deadline" in tool_text(response).lower()
            assert elapsed < 1.8
            assert len(upstream.requests) == 1


@pytest.mark.parametrize("status", [200, 502])
def test_stdio_oversized_response_is_rejected_without_retry(status: int) -> None:
    payload: Any = (
        {**SUCCESS_SEARCH, "padding": "x" * 1024}
        if status == 200
        else upstream_error("x" * 4096)
    )
    if status != 200:
        payload["error"]["message"] = "x" * 4096
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    with FakeUpstream() as upstream:
        upstream.enqueue(
            StubReply(
                status,
                raw=raw,
                headers={"Content-Type": "application/json", "Retry-After": "0"},
            )
        )
        with McpStdioClient(
            upstream.base_url,
            extra_env={"SCOUT_TEST_MAX_RESPONSE_BYTES": "256"},
        ) as client:
            client.initialize()
            response = client.call_tool("deepseek_search", {"query": "large response"})
            result = tool_result(response)
            assert result.get("isError") is True
            text = tool_text(response)
            assert "limit" in text.lower()
            if status != 200:
                assert f"HTTP {status}" in text
            assert len(upstream.requests) == 1


def test_stdio_oversized_compressed_response_is_bounded_after_decode() -> None:
    payload = {"results": [{"content": "x" * 4096}]}
    raw = json.dumps(payload).encode("utf-8")
    compressed = gzip.compress(raw)
    assert len(compressed) < 256 < len(raw)
    with FakeUpstream() as upstream:
        upstream.enqueue(
            StubReply(
                200,
                raw=compressed,
                headers={
                    "Content-Type": "application/json",
                    "Content-Encoding": "gzip",
                },
            )
        )
        with McpStdioClient(
            upstream.base_url,
            extra_env={"SCOUT_TEST_MAX_RESPONSE_BYTES": "256"},
        ) as client:
            client.initialize()
            response = client.call_tool("deepseek_search", {"query": "gzip bomb"})
            result = tool_result(response)
            assert result.get("isError") is True
            assert "limit" in tool_text(response).lower()
            assert len(upstream.requests) == 1


def test_stdio_raw_bytes_are_capped_before_empty_gzip_tail_is_consumed() -> None:
    empty_gzip_members = tuple(gzip.compress(b"") for _ in range(400))
    assert len(empty_gzip_members[0]) == 20
    with FakeUpstream() as upstream:
        upstream.enqueue(
            StubReply(
                200,
                chunks=empty_gzip_members,
                chunk_delay=0.01,
                send_content_length=False,
                headers={"Content-Type": "application/json", "Content-Encoding": "gzip"},
            )
        )
        with McpStdioClient(
            upstream.base_url,
            extra_env={"SCOUT_TEST_MAX_RESPONSE_BYTES": "256"},
        ) as client:
            client.initialize()
            started = time.monotonic()
            response = client.call_tool("deepseek_search", {"query": "empty gzip tail"})
            elapsed = time.monotonic() - started
            result = tool_result(response)
            assert result.get("isError") is True
            assert "limit" in tool_text(response).lower()
            assert len(gzip.compress(b"") * 400) == 8000
            assert len(upstream.requests) == 1
            assert upstream.responses_sent == 0
            assert elapsed < 1.5


def test_stdio_global_rate_limit_is_shared_by_all_three_tools_and_recovers() -> None:
    with FakeUpstream() as upstream:
        upstream.enqueue(
            StubReply(200, SUCCESS_SEARCH),
            StubReply(200, SUCCESS_FETCH),
            StubReply(200, SUCCESS_IMAGE),
            StubReply(200, SUCCESS_SEARCH),
        )
        with McpStdioClient(
            upstream.base_url,
            extra_env={
                "SCOUT_TEST_RATE_LIMIT_CALLS": "3",
                "SCOUT_TEST_RATE_LIMIT_WINDOW": "2.0",
            },
        ) as client:
            client.initialize()
            first = tool_result(client.call_tool("deepseek_search", {"query": "one"}))
            second = tool_result(
                client.call_tool("deepseek_fetch", {"url": "https://example.com/two"})
            )
            third = tool_result(
                client.call_tool(
                    "deepseek_image_search", {"type": "text_to_image", "query": "three"}
                )
            )
            fourth_response = client.call_tool("deepseek_search", {"query": "four"})
            fourth = tool_result(fourth_response)

            assert first.get("isError", False) is False
            assert second.get("isError", False) is False
            assert third.get("isError", False) is False
            assert fourth.get("isError") is True
            assert "rate limit" in tool_text(fourth_response).lower()
            assert len(upstream.requests) == 3
            assert [tool["name"] for tool in client.list_tools()] == [
                "deepseek_search",
                "deepseek_fetch",
                "deepseek_image_search",
            ]

            time.sleep(2.05)
            fifth = tool_result(client.call_tool("deepseek_search", {"query": "five"}))
            assert fifth.get("isError", False) is False
            assert len(upstream.requests) == 4


def test_stdio_concurrency_limit_rejects_without_queueing_and_recovers() -> None:
    with FakeUpstream() as upstream:
        upstream.enqueue(
            StubReply(200, SUCCESS_SEARCH, delay=0.35),
            StubReply(200, SUCCESS_FETCH),
            StubReply(200, SUCCESS_SEARCH),
        )
        with McpStdioClient(
            upstream.base_url,
            extra_env={"SCOUT_TEST_MAX_CONCURRENT": "1"},
        ) as client:
            client.initialize()
            first_id = client.begin_request(
                "tools/call",
                {"name": "deepseek_search", "arguments": {"query": "first"}},
            )
            upstream.wait_for_requests(1)
            second_response = client.call_tool("deepseek_fetch", {"url": "https://example.com"})
            second = tool_result(second_response)
            assert second.get("isError") is True
            assert "concurrent" in tool_text(second_response).lower()
            assert len(upstream.requests) == 1

            first = tool_result(client.wait_for_response(first_id, timeout=3))
            assert first.get("isError", False) is False
            third = tool_result(client.call_tool("deepseek_fetch", {"url": "https://example.com/again"}))
            assert third.get("isError", False) is False
            assert len(upstream.requests) == 2


def test_stdio_cancel_during_backoff_prevents_the_next_attempt() -> None:
    with FakeUpstream() as upstream:
        upstream.enqueue(
            StubReply(
                500,
                upstream_error("wait before retry", "server_error"),
                headers={"Retry-After": "1.2"},
            ),
            StubReply(200, SUCCESS_SEARCH),
        )
        with McpStdioClient(upstream.base_url) as client:
            client.initialize()
            request_id = client.begin_request(
                "tools/call",
                {"name": "deepseek_search", "arguments": {"query": "cancel backoff"}},
            )
            upstream.wait_for_requests(1)
            upstream.wait_for_responses_sent(1)
            time.sleep(0.3)
            client.cancel(request_id)

            next_response = client.call_tool("deepseek_search", {"query": "still available"})
            next_result = tool_result(next_response)
            assert next_result.get("isError", False) is False
            assert len(upstream.requests) == 2
            time.sleep(1.0)
            assert len(upstream.requests) == 2
            assert "result" in client.request("ping", {}, timeout=3)


def test_stdio_closed_stdin_during_backoff_prevents_the_next_attempt() -> None:
    with FakeUpstream() as upstream:
        upstream.enqueue(
            StubReply(
                500,
                upstream_error("wait before retry", "server_error"),
                headers={"Retry-After": "1.2"},
            ),
            StubReply(200, SUCCESS_SEARCH),
        )
        client = McpStdioClient(upstream.base_url)
        try:
            client.initialize()
            client.begin_request(
                "tools/call",
                {"name": "deepseek_search", "arguments": {"query": "close during backoff"}},
            )
            upstream.wait_for_requests(1)
            upstream.wait_for_responses_sent(1)
            time.sleep(0.3)
            client.close_stdin()
            time.sleep(0.3)
            assert len(upstream.requests) == 1
            assert client.wait_for_exit(timeout=3) == 0
            time.sleep(0.8)
            assert len(upstream.requests) == 1
        finally:
            client.close()


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("deepseek_search", {"query": "strict", "count": True}),
        ("deepseek_search", {"query": "strict", "count": "2"}),
        ("deepseek_search", {"query": "strict", "need_content": 1}),
    ],
)
def test_stdio_strict_input_validation_rejects_coerced_types(
    name: str, arguments: dict[str, Any]
) -> None:
    with FakeUpstream() as upstream, McpStdioClient(upstream.base_url) as client:
        client.initialize()
        response = client.call_tool(name, arguments)
        result = tool_result(response)
        assert result.get("isError") is True
        assert upstream.requests == []
