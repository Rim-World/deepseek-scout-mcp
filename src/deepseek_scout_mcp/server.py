"""DeepSeek Scout MCP Server.

将 DeepSeek 的 /v1/tools/search 与 /v1/tools/fetch 封装为 MCP 工具。
以 stdio 方式本地运行，API Key 通过环境变量 DEEPSEEK_API_KEY 提供。
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import math
import os
import threading
import time
from collections import deque
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Annotated, Any
from urllib.parse import urlsplit

import httpx2
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.middleware import Middleware
from pydantic import Field

__version__ = "0.1.10"

logger = logging.getLogger(__name__)

DEEPSEEK_BASE_URL = "https://api.deepseek.com"
CONNECT_TIMEOUT_SECONDS = 10.0
READ_TIMEOUT_SECONDS = 60.0
WRITE_TIMEOUT_SECONDS = 10.0
POOL_TIMEOUT_SECONDS = 10.0
CALL_DEADLINE_SECONDS = 120.0
MAX_RESPONSE_BYTES = 16 * 1024 * 1024
RESPONSE_CHUNK_BYTES = 64 * 1024
MAX_ATTEMPTS = 3
RETRY_BASE_DELAY_SECONDS = 1.0
MAX_RETRY_DELAY_SECONDS = 30.0
RATE_LIMIT_MAX_CALLS = 100
RATE_LIMIT_WINDOW_SECONDS = 60.0
MAX_CONCURRENT_REQUESTS = 8
_MAX_ERROR_DETAIL_CHARS = 300
_sleep = asyncio.sleep


class SlidingWindowRateLimiter:
    """进程内的精确滚动窗口限流器，供所有 MCP 工具调用共享。"""

    def __init__(
        self,
        max_calls: int = RATE_LIMIT_MAX_CALLS,
        window_seconds: float = RATE_LIMIT_WINDOW_SECONDS,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_calls < 1 or window_seconds <= 0:
            raise ValueError("max_calls must be at least 1 and window_seconds must be positive")
        self.max_calls = max_calls
        self.window_seconds = float(window_seconds)
        self._clock = clock
        self._accepted: deque[float] = deque()
        self._lock = threading.Lock()

    def try_acquire(self) -> tuple[bool, float]:
        """接受一次调用；拒绝时返回最早额度释放前的大致等待秒数。"""
        with self._lock:
            now = self._clock()
            cutoff = now - self.window_seconds
            while self._accepted and self._accepted[0] <= cutoff:
                self._accepted.popleft()
            if len(self._accepted) >= self.max_calls:
                retry_after = self._accepted[0] + self.window_seconds - now
                return False, max(0.0, retry_after)
            self._accepted.append(now)
            return True, 0.0


class InFlightLimiter:
    """非阻塞的在途 HTTP 尝试上限；满额时立即拒绝。"""

    def __init__(self, limit: int = MAX_CONCURRENT_REQUESTS) -> None:
        if limit < 1:
            raise ValueError("limit must be at least 1")
        self.limit = limit
        self._semaphore = threading.BoundedSemaphore(limit)

    def try_enter(self) -> bool:
        return self._semaphore.acquire(blocking=False)

    def leave(self) -> None:
        self._semaphore.release()


_TOOL_RATE_LIMITER = SlidingWindowRateLimiter()
_HTTP_IN_FLIGHT = InFlightLimiter()


class _ToolRateLimitMiddleware(Middleware):
    async def on_call_tool(self, context: Any, call_next: Any) -> Any:
        allowed, retry_after = _TOOL_RATE_LIMITER.try_acquire()
        if not allowed:
            raise ToolError(
                f"Server tool rate limit exceeded: at most {RATE_LIMIT_MAX_CALLS} calls per "
                f"{RATE_LIMIT_WINDOW_SECONDS:g} seconds across all tools. "
                f"Retry after {retry_after:.2f} seconds."
            )
        return await call_next(context)


mcp = FastMCP(
    name="DeepSeek Scout",
    version=__version__,
    middleware=[_ToolRateLimitMiddleware()],
    strict_input_validation=True,
)


class _CallDeadlineExceeded(Exception):
    pass


class _ResponseTooLarge(Exception):
    pass


@dataclass(frozen=True, slots=True)
class _HTTPResponse:
    status_code: int
    headers: dict[str, str]
    body: bytes

    def json(self) -> Any:
        return json.loads(self.body)


class _RawResponseLimiter(httpx2.AsyncByteStream):
    """在原始字节进入解码器前计数；越限立即抛错并关闭底层流。"""

    def __init__(self, stream: httpx2.AsyncByteStream, max_bytes: int) -> None:
        self._stream = stream
        self._max_bytes = max_bytes
        self._received = 0
        self._closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        iterator = self._stream.__aiter__()
        try:
            async for chunk in iterator:
                self._received += len(chunk)
                if self._received > self._max_bytes:
                    raise _ResponseTooLarge
                yield chunk
        finally:
            if inspect.isasyncgen(iterator):
                await iterator.aclose()
            await self._close()

    async def _close(self) -> None:
        if not self._closed:
            self._closed = True
            await self._stream.aclose()

    async def aclose(self) -> None:
        await self._close()


def _brief_text(value: object, limit: int = _MAX_ERROR_DETAIL_CHARS) -> str:
    """把任意值压成有界的单行文本，避免回显完整 HTML 或超长错误。"""
    text = " ".join(str(value).split())
    if len(text) <= limit:
        return text
    if limit <= 3:
        return text[:limit]
    return text[: limit - 3] + "..."


def _get_api_key() -> str:
    api_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    if not api_key:
        raise ToolError(
            "DEEPSEEK_API_KEY is not set or is empty. Set it in the MCP server "
            "environment before calling deepseek_search or deepseek_fetch."
        )
    return api_key


def _headers() -> dict[str, str]:
    """构造请求 DeepSeek API 的请求头，Key 只从环境变量读取并去除首尾空白。"""
    return {
        "Authorization": f"Bearer {_get_api_key()}",
        "Content-Type": "application/json",
    }


def _validate_query(query: str) -> None:
    if len(query) < 1 or len(query) > 10000:
        raise ToolError("query must contain between 1 and 10000 Unicode characters")
    if not query.strip():
        raise ToolError("query must contain at least one non-whitespace character")


def _validate_count(count: int) -> None:
    if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 50:
        raise ToolError("count must be an integer between 1 and 50")


def _validate_fetch_url(url: str) -> None:
    if len(url) < 1 or len(url) > 8192:
        raise ToolError("url must contain between 1 and 8192 characters")
    if any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in url):
        raise ToolError("url must not contain whitespace or control characters")
    try:
        parsed = urlsplit(url)
        hostname = parsed.hostname
        _ = parsed.port
    except ValueError:
        raise ToolError("url is not a valid HTTP(S) URL") from None
    if parsed.scheme.lower() not in {"http", "https"}:
        raise ToolError("url must use the http or https scheme")
    if not hostname:
        raise ToolError("url must include a host")
    if parsed.username is not None or parsed.password is not None:
        raise ToolError("url must not include a username or password")


def _is_retryable_status(status_code: int) -> bool:
    return status_code in {408, 429} or 500 <= status_code <= 599


def _parse_retry_after(value: str) -> float | None:
    """解析 Retry-After 的秒数或 HTTP-date；无法解析时返回 None。"""
    text = value.strip()
    if not text:
        return None
    try:
        seconds = float(text)
    except ValueError:
        pass
    else:
        if math.isfinite(seconds) and seconds >= 0:
            return seconds
        return None
    try:
        retry_at = parsedate_to_datetime(text)
    except (TypeError, ValueError, OverflowError):
        return None
    if retry_at is None:
        return None
    if retry_at.tzinfo is None:
        retry_at = retry_at.replace(tzinfo=timezone.utc)
    return max(0.0, (retry_at - datetime.now(timezone.utc)).total_seconds())


def _retry_delay(attempt: int, response: _HTTPResponse | None = None) -> float:
    """返回当前失败后的等待秒数；优先使用合法 Retry-After，否则指数退避。"""
    if response is not None:
        retry_after_header = response.headers.get("retry-after")
        if retry_after_header is not None:
            retry_after = _parse_retry_after(retry_after_header)
            if retry_after is not None:
                return retry_after
    backoff = RETRY_BASE_DELAY_SECONDS * (2 ** (attempt - 1))
    return min(float(backoff), float(MAX_RETRY_DELAY_SECONDS))


def _extract_error_detail(response: _HTTPResponse) -> str:
    """从上游错误对象提取有界摘要；非 JSON 响应只返回固定说明。"""
    try:
        data = response.json()
    except ValueError:
        return "response body is not valid JSON"
    if not isinstance(data, dict):
        return "upstream returned an error response that is not a JSON object"
    error = data.get("error")
    if isinstance(error, str):
        return _brief_text(error) or "upstream returned an error response"
    if not isinstance(error, dict):
        return "upstream returned an error response"
    message_text = ""
    message = error.get("message")
    if message is not None and str(message).strip():
        message_text = str(message)
    kind_parts: list[str] = []
    seen: set[str] = set()
    for key in ("type", "code"):
        value = error.get(key)
        if value is None:
            continue
        text = str(value).strip()
        if text and text not in seen:
            seen.add(text)
            kind_parts.append(f"{key}={_brief_text(text, 120)}")
    kind_suffix = " | ".join(kind_parts)
    if message_text and kind_suffix:
        # Reserve room for type/code so a long message cannot hide the error class.
        message_limit = max(4, _MAX_ERROR_DETAIL_CHARS - len(kind_suffix) - 3)
        return _brief_text(f"{_brief_text(message_text, message_limit)} | {kind_suffix}")
    if message_text:
        return _brief_text(message_text)
    if kind_suffix:
        return _brief_text(kind_suffix)
    return "upstream returned an error response"


def _format_http_error(response: _HTTPResponse, attempt: int = 1) -> str:
    detail = _extract_error_detail(response)
    parts = [f"DeepSeek API returned HTTP {response.status_code}: {detail}"]
    request_id = response.headers.get("x-request-id") or response.headers.get("x-ds-trace-id")
    if request_id:
        parts.append(f"request_id={_brief_text(request_id, 120)}")
    parts.append(f"attempt {attempt}/{MAX_ATTEMPTS}")
    return " | ".join(parts)


async def _read_response_body(response: httpx2.Response) -> bytes:
    """按解码后字节数读取正文并执行硬上限；停止读取时由调用方关闭连接。"""
    declared = response.headers.get("content-length")
    if declared is not None:
        try:
            if int(declared) > MAX_RESPONSE_BYTES:
                raise _ResponseTooLarge
        except ValueError:
            pass

    body = bytearray()
    async for chunk in response.aiter_bytes(chunk_size=RESPONSE_CHUNK_BYTES):
        if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
            raise _ResponseTooLarge
        if response.num_bytes_downloaded > MAX_RESPONSE_BYTES:
            raise _ResponseTooLarge
        body.extend(chunk)
    if response.num_bytes_downloaded > MAX_RESPONSE_BYTES:
        raise _ResponseTooLarge
    return bytes(body)


async def _post_once(
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    deadline: float,
) -> _HTTPResponse:
    """执行一次可取消的流式 POST；单次取消会关闭对应连接。"""
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise _CallDeadlineExceeded
    timeout = httpx2.Timeout(
        connect=min(CONNECT_TIMEOUT_SECONDS, remaining),
        read=min(READ_TIMEOUT_SECONDS, remaining),
        write=min(WRITE_TIMEOUT_SECONDS, remaining),
        pool=min(POOL_TIMEOUT_SECONDS, remaining),
    )
    try:
        async with asyncio.timeout(remaining):
            async with httpx2.AsyncClient(
                timeout=timeout,
                follow_redirects=False,
            ) as client:
                async with client.stream("POST", url, headers=headers, json=payload) as response:
                    status = response.status_code
                    response_headers = {key.lower(): value for key, value in response.headers.items()}
                    response.stream = _RawResponseLimiter(response.stream, MAX_RESPONSE_BYTES)
                    try:
                        body = await _read_response_body(response)
                    except _ResponseTooLarge:
                        raise ToolError(
                            f"DeepSeek API returned HTTP {status}, but the response body exceeds "
                            f"the {MAX_RESPONSE_BYTES}-byte response size limit"
                        ) from None
                    except httpx2.DecodingError:
                        raise ToolError(
                            f"DeepSeek API returned HTTP {status}, but the response body "
                            "could not be decoded"
                        ) from None
                    return _HTTPResponse(status, response_headers, body)
    except TimeoutError as exc:
        raise _CallDeadlineExceeded from exc


async def _request_json(endpoint: str, payload: dict[str, Any]) -> dict[str, Any]:
    """唯一 HTTP 入口：全局并发/时限控制、有限重试、错误映射与 JSON 校验。"""
    headers = _headers()
    url = f"{DEEPSEEK_BASE_URL}{endpoint}"
    deadline = time.monotonic() + CALL_DEADLINE_SECONDS

    for attempt in range(1, MAX_ATTEMPTS + 1):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ToolError(
                f"DeepSeek API call exceeded the {CALL_DEADLINE_SECONDS:g}s total deadline "
                f"before attempt {attempt}/{MAX_ATTEMPTS}; not retrying"
            )
        if not _HTTP_IN_FLIGHT.try_enter():
            raise ToolError(
                f"Too many concurrent DeepSeek API requests: the per-process limit is "
                f"{MAX_CONCURRENT_REQUESTS}; retry later"
            )
        try:
            try:
                response = await _post_once(url, headers, payload, deadline)
            except _CallDeadlineExceeded:
                raise ToolError(
                    f"DeepSeek API call exceeded the {CALL_DEADLINE_SECONDS:g}s total deadline "
                    f"on attempt {attempt}/{MAX_ATTEMPTS}; not retrying"
                ) from None
            except (httpx2.ConnectError, httpx2.ConnectTimeout) as exc:
                if attempt >= MAX_ATTEMPTS:
                    raise ToolError(
                        f"DeepSeek API request failed after {attempt} attempts: "
                        f"{type(exc).__name__}: {_brief_text(str(exc))}"
                    ) from exc
                delay = _retry_delay(attempt)
                remaining = deadline - time.monotonic()
                if delay >= remaining:
                    raise ToolError(
                        f"DeepSeek API call cannot retry after {type(exc).__name__}: "
                        f"the {delay:g}s wait exceeds the remaining {max(0.0, remaining):.2f}s "
                        f"of the {CALL_DEADLINE_SECONDS:g}s total deadline"
                    ) from exc
                logger.warning(
                    "DeepSeek API connection error %s; retrying in %.2f s (attempt %s/%s)",
                    type(exc).__name__,
                    delay,
                    attempt,
                    MAX_ATTEMPTS,
                )
                await _sleep(delay)
                continue
            except httpx2.RequestError as exc:
                raise ToolError(
                    f"DeepSeek API request ended with an unconfirmed outcome on attempt "
                    f"{attempt}/{MAX_ATTEMPTS}: {type(exc).__name__}: {_brief_text(str(exc))}. "
                    "Not retrying because the request may have been processed and billed."
                ) from exc
        finally:
            _HTTP_IN_FLIGHT.leave()

        status = response.status_code
        if not 200 <= status < 300:
            error_message = _format_http_error(response, attempt)
            if not _is_retryable_status(status):
                raise ToolError(error_message)
            delay = _retry_delay(attempt, response)
            if delay > MAX_RETRY_DELAY_SECONDS:
                raise ToolError(
                    f"{error_message} | Retry-After requires {delay:g}s, exceeding the "
                    f"{MAX_RETRY_DELAY_SECONDS:g}s retry wait limit; not retrying"
                )
            if attempt >= MAX_ATTEMPTS:
                raise ToolError(error_message)
            remaining = deadline - time.monotonic()
            if delay >= remaining:
                raise ToolError(
                    f"{error_message} | Retry wait {delay:g}s exceeds the remaining "
                    f"{max(0.0, remaining):.2f}s of the {CALL_DEADLINE_SECONDS:g}s total "
                    "deadline; not retrying"
                )
            logger.warning(
                "DeepSeek API returned HTTP %s; retrying in %.2f s (attempt %s/%s)",
                status,
                delay,
                attempt,
                MAX_ATTEMPTS,
            )
            await _sleep(delay)
            continue

        try:
            data = response.json()
        except ValueError as exc:
            raise ToolError(
                f"DeepSeek API returned HTTP {status}, but the response body is not valid JSON"
            ) from exc
        if not isinstance(data, dict):
            raise ToolError(
                f"DeepSeek API returned HTTP {status}, but the JSON response is not a JSON object"
            )
        return data

    raise ToolError("DeepSeek API request failed without a response")


@mcp.tool(
    name="deepseek_search",
    description=(
        "使用 DeepSeek 搜索引擎搜索网页，返回结构化结果列表。"
        "支持 site:、-site:、引号等搜索语法。"
        "API Key 由服务端通过环境变量 DEEPSEEK_API_KEY 提供，"
        "无需也不能在工具参数中提供。"
    ),
)
async def deepseek_search(
    query: Annotated[
        str,
        Field(
            min_length=1,
            max_length=10000,
            pattern=r"\S",
            description=(
                "搜索词，1～10000 个 Unicode 字符，不能全为空白。"
                '支持 site:、-site:、"精确短语"、lang:、after:、before: 等搜索语法'
            ),
        ),
    ],
    count: Annotated[
        int, Field(description="返回结果条数，1～50，默认 10", ge=1, le=50)
    ] = 10,
    ori_question: Annotated[
        str | None,
        Field(
            max_length=10000,
            description="触发本次搜索的原始问题，1～10000 个字符；空字符串或 null 表示不提供",
        ),
    ] = None,
    localization: Annotated[
        str,
        Field(description="用于优先返回本地化搜索结果的 IP 地址，默认为空字符串"),
    ] = "",
    need_content: Annotated[
        bool, Field(description="是否在结果中返回网页正文 content")
    ] = False,
) -> dict[str, Any]:
    """按关键词搜索网页，返回结构化结果列表。"""
    _validate_query(query)
    _validate_count(count)
    if ori_question is not None and len(ori_question) > 10000:
        raise ToolError("ori_question must contain at most 10000 characters")

    payload: dict[str, Any] = {
        "query": query,
        "count": count,
        "need_content": need_content,
    }
    if ori_question:
        payload["ori_question"] = ori_question
    if localization:
        payload["localization"] = localization

    return await _request_json("/v1/tools/search", payload)


@mcp.tool(
    name="deepseek_fetch",
    description=(
        "抓取指定网页，并以 Markdown 文本返回正文内容。"
        "API Key 由服务端通过环境变量 DEEPSEEK_API_KEY 提供，"
        "无需也不能在工具参数中提供。"
    ),
)
async def deepseek_fetch(
    url: Annotated[
        str,
        Field(
            min_length=1,
            max_length=8192,
            description=(
                "要抓取的网页地址，长度不超过 8192，必须为含 host 的 HTTP/HTTPS URL，"
                "且不能携带用户名或密码"
            ),
        ),
    ],
) -> dict[str, Any]:
    """抓取单个网页，返回页面标题与 Markdown 格式的正文。"""
    _validate_fetch_url(url)
    return await _request_json("/v1/tools/fetch", {"url": url})


def run() -> None:
    """本地运行入口：以禁用装饰横幅的 stdio 方式启动 MCP 服务。"""
    mcp.run(transport="stdio", show_banner=False)
