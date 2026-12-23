"""Small real-process MCP client and local HTTP upstream used by E2E tests."""

from __future__ import annotations

import http.server
import json
import os
import queue
import subprocess
import sys
import threading
import time
from collections import deque
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from pathlib import Path
from types import TracebackType
from typing import Any


SRC = Path(__file__).resolve().parents[1] / "src"
TESTS = Path(__file__).resolve().parent
CHILD_SCRIPT = TESTS / "_mcp_child.py"


@dataclass
class StubReply:
    status: int = 200
    payload: Any = None
    headers: dict[str, str] = field(default_factory=dict)
    raw: bytes | None = None
    delay: float = 0.0
    chunks: tuple[bytes, ...] | None = None
    chunk_delay: float = 0.0
    send_content_length: bool = True


class _FakeUpstream:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._requests_changed = threading.Condition(self._lock)
        self._replies: deque[StubReply] = deque()
        self.requests: list[dict[str, Any]] = []
        self.responses_sent = 0
        self._httpd = _HttpServer(("127.0.0.1", 0), _Handler)
        self._httpd.state = self
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            kwargs={"poll_interval": 0.02},
            daemon=True,
        )
        self.base_url = f"http://127.0.0.1:{self._httpd.server_port}"

    def enqueue(self, *replies: StubReply) -> None:
        with self._lock:
            self._replies.extend(replies)

    def next_reply(self, record: dict[str, Any]) -> StubReply:
        with self._lock:
            self.requests.append(record)
            self._requests_changed.notify_all()
            if self._replies:
                return self._replies.popleft()
        return StubReply(
            500,
            {
                "error": {
                    "message": "unexpected request without a queued test reply",
                    "type": "test_harness_error",
                    "code": "test_harness_error",
                }
             },
        )

    def wait_for_requests(self, count: int, *, timeout: float = 3.0) -> None:
        deadline = time.monotonic() + timeout
        with self._requests_changed:
            while len(self.requests) < count:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(
                        f"expected {count} upstream request(s), observed {len(self.requests)}"
                    )
                self._requests_changed.wait(remaining)

    def mark_response_sent(self) -> None:
        with self._lock:
            self.responses_sent += 1
            self._requests_changed.notify_all()

    def wait_for_responses_sent(self, count: int, *, timeout: float = 3.0) -> None:
        deadline = time.monotonic() + timeout
        with self._requests_changed:
            while self.responses_sent < count:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(
                        f"expected {count} completed upstream response(s), observed {self.responses_sent}"
                    )
                self._requests_changed.wait(remaining)

    def __enter__(self) -> _FakeUpstream:
        self._thread.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=3)


class _HttpServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    state: _FakeUpstream


class _Handler(http.server.BaseHTTPRequestHandler):
    server: _HttpServer

    def log_message(self, format: str, *args: object) -> None:
        return

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body_bytes = self.rfile.read(length)
        try:
            body: Any = json.loads(body_bytes.decode("utf-8")) if body_bytes else None
        except (UnicodeDecodeError, json.JSONDecodeError):
            body = None
        record = {
            "path": self.path,
            "headers": {key.lower(): value for key, value in self.headers.items()},
            "body": body,
        }
        reply = self.server.state.next_reply(record)
        if reply.delay:
            time.sleep(reply.delay)
        raw = reply.raw
        if reply.chunks is not None:
            raw = b"".join(reply.chunks)
        elif raw is None:
            raw = json.dumps(reply.payload, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(reply.status)
            if not any(key.lower() == "content-type" for key in reply.headers):
                self.send_header("Content-Type", "application/json; charset=utf-8")
            for key, value in reply.headers.items():
                self.send_header(key, value)
            if reply.send_content_length:
                self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            if reply.chunks is None:
                self.wfile.write(raw)
                self.wfile.flush()
            else:
                for chunk in reply.chunks:
                    self.wfile.write(chunk)
                    self.wfile.flush()
                    if reply.chunk_delay:
                        time.sleep(reply.chunk_delay)
            self.server.state.mark_response_sent()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            return


class McpStdioClient(AbstractContextManager["McpStdioClient"]):
    def __init__(
        self,
        base_url: str,
        *,
        api_key: str | None = "integration-test-key",
        extra_env: dict[str, str] | None = None,
        remove_env: tuple[str, ...] = (),
    ) -> None:
        env = os.environ.copy()
        for name in (
            "FASTMCP_SHOW_SERVER_BANNER",
            "PYTHONUTF8",
            "PYTHONIOENCODING",
            "PYTHONLEGACYWINDOWSSTDIO",
            "DEEPSEEK_API_KEY",
        ):
            env.pop(name, None)
        existing_pythonpath = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = str(SRC) + (os.pathsep + existing_pythonpath if existing_pythonpath else "")
        env["PYTHONIOENCODING"] = "utf-8"
        env["SCOUT_TEST_BASE_URL"] = base_url
        if api_key is not None:
            env["DEEPSEEK_API_KEY"] = api_key
        if extra_env:
            env.update(extra_env)
        for name in remove_env:
            env.pop(name, None)
        self._proc = subprocess.Popen(
            [sys.executable, str(CHILD_SCRIPT)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(SRC.parent),
            env=env,
        )
        self._lines: queue.Queue[bytes | None] = queue.Queue()
        self._stderr = bytearray()
        self._stderr_lock = threading.Lock()
        self._stdout_thread = threading.Thread(target=self._read_stdout, daemon=True)
        self._stderr_thread = threading.Thread(target=self._read_stderr, daemon=True)
        self._stdout_thread.start()
        self._stderr_thread.start()
        self._next_id = 0
        self._write_lock = threading.Lock()
        self._responses: dict[int, dict[str, Any]] = {}
        self.notifications: list[dict[str, Any]] = []

    def _read_stdout(self) -> None:
        assert self._proc.stdout is not None
        try:
            for raw_line in self._proc.stdout:
                self._lines.put(raw_line)
        finally:
            self._lines.put(None)

    def _read_stderr(self) -> None:
        assert self._proc.stderr is not None
        while True:
            chunk = self._proc.stderr.read(4096)
            if not chunk:
                break
            with self._stderr_lock:
                self._stderr.extend(chunk)

    def _send(self, message: dict[str, Any]) -> None:
        assert self._proc.stdin is not None
        payload = json.dumps(message, ensure_ascii=False).encode("utf-8") + b"\n"
        with self._write_lock:
            self._proc.stdin.write(payload)
            self._proc.stdin.flush()

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        message: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        self._send(message)

    def request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float = 20.0,
    ) -> dict[str, Any]:
        request_id = self.begin_request(method, params)
        return self.wait_for_response(request_id, timeout=timeout)

    def begin_request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
    ) -> int:
        self._next_id += 1
        request_id = self._next_id
        message: dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": method,
        }
        if params is not None:
            message["params"] = params
        self._send(message)
        return request_id

    def wait_for_response(self, request_id: int, *, timeout: float = 20.0) -> dict[str, Any]:
        buffered = self._responses.pop(request_id, None)
        if buffered is not None:
            return buffered
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"timed out waiting for MCP response to {method}")
            try:
                raw_line = self._lines.get(timeout=min(remaining, 0.25))
            except queue.Empty:
                if self._proc.poll() is not None:
                    raise RuntimeError(
                        f"MCP server exited with {self._proc.returncode}: "
                        + self.stderr_bytes().decode("utf-8", errors="replace")[-1000:]
                    )
                continue
            if raw_line is None:
                raise RuntimeError(
                    f"MCP server closed stdout while waiting for {method}: "
                    + self.stderr_bytes().decode("utf-8", errors="replace")[-1000:]
                )
            decoded = json.loads(raw_line.decode("utf-8"))
            if decoded.get("id") == request_id:
                return decoded
            if "id" not in decoded:
                self.notifications.append(decoded)
            elif isinstance(decoded.get("id"), int):
                self._responses[decoded["id"]] = decoded

    def initialize(self, *, timeout: float = 20.0) -> dict[str, Any]:
        response = self.request(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "deepseek-scout-tests", "version": "0.1.10"},
            },
            timeout=timeout,
        )
        if "error" in response:
            raise AssertionError(f"initialize failed: {response['error']}")
        self.notify("notifications/initialized")
        return response["result"]

    def list_tools(self, *, timeout: float = 20.0) -> list[dict[str, Any]]:
        response = self.request("tools/list", {}, timeout=timeout)
        if "error" in response:
            raise AssertionError(f"tools/list failed: {response['error']}")
        return response["result"]["tools"]

    def call_tool(
        self,
        name: str,
        arguments: dict[str, Any],
        *,
        timeout: float = 30.0,
    ) -> dict[str, Any]:
        return self.request(
            "tools/call",
            {"name": name, "arguments": arguments},
            timeout=timeout,
        )

    def cancel(self, request_id: int, reason: str = "test cancellation") -> None:
        self.notify("notifications/cancelled", {"requestId": request_id, "reason": reason})

    def stderr_bytes(self) -> bytes:
        with self._stderr_lock:
            return bytes(self._stderr)

    @property
    def returncode(self) -> int | None:
        return self._proc.poll()

    def close_stdin(self) -> None:
        if self._proc.stdin is not None:
            try:
                self._proc.stdin.close()
            except OSError:
                pass

    def wait_for_exit(self, *, timeout: float = 8.0) -> int | None:
        try:
            return self._proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            return None

    def close(self) -> None:
        self.close_stdin()
        try:
            self._proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                self._proc.wait(timeout=4)
        self._stdout_thread.join(timeout=3)
        self._stderr_thread.join(timeout=3)

    def __enter__(self) -> McpStdioClient:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()


def tool_result(response: dict[str, Any]) -> dict[str, Any]:
    """Return an MCP tools/call result or fail loudly for a JSON-RPC protocol error."""

    if "error" in response:
        raise AssertionError(f"tools/call returned JSON-RPC error: {response['error']}")
    return response["result"]


def tool_text(response: dict[str, Any]) -> str:
    result = tool_result(response)
    texts: list[str] = []
    for item in result.get("content", []):
        if isinstance(item, dict) and item.get("type") == "text":
            texts.append(str(item.get("text", "")))
    return "\n".join(texts)


def error_payload(
    message: str,
    error_type: str = "invalid_request_error",
    code: str | None = None,
) -> dict[str, Any]:
    return {
        "error": {
            "message": message,
            "type": error_type,
            "param": None,
            "code": error_type if code is None else code,
        }
    }
