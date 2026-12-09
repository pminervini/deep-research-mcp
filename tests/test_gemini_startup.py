"""Exercise Gemini interaction creation over real MCP stdio and loopback HTTP."""

import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading
import time

import pytest
from mcp import ClientSession, StdioServerParameters, stdio_client


@pytest.mark.integration
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case,retry_after",
    [
        ("completed", None),
        ("missing-id", None),
        ("rate-limited", None),
        ("rate-limited", "17"),
        ("rate-limited", "Wed, 21 Oct 2037 07:28:00 GMT"),
        ("rate-limited", "private-header-marker"),
        pytest.param("stalled", None, marks=pytest.mark.slow),
    ],
)
async def test_gemini_create_over_stdio(
    tmp_path: Path, case: str, retry_after: str | None
) -> None:
    calls: list[tuple[str, str]] = []
    release = threading.Event()
    report = "# Report from the completed interaction"

    class Handler(BaseHTTPRequestHandler):
        """Serve the create response and record any subsequent polls."""

        def reply(self, status: int, data: dict) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            if retry_after is not None:
                self.send_header("Retry-After", retry_after)
            self.end_headers()
            self.wfile.write(json.dumps(data).encode())

        def do_POST(self) -> None:
            calls.append((self.command, self.path))
            self.rfile.read(int(self.headers["Content-Length"]))
            if case == "stalled":
                release.wait(45)
            elif case == "rate-limited":
                self.reply(
                    429, {"error": {"code": 429, "message": "private-body-marker"}}
                )
            elif case == "missing-id":
                self.reply(200, {"status": "in_progress"})
            else:
                self.reply(200, {"status": "in_progress", "id": "job-29"})

        def do_GET(self) -> None:
            calls.append((self.command, self.path.partition("?")[0]))
            self.reply(
                200,
                {
                    "id": "job-29",
                    "status": "completed",
                    "steps": [
                        {
                            "type": "model_output",
                            "content": [{"type": "text", "text": report}],
                        }
                    ],
                },
            )

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as http:
        thread = threading.Thread(target=http.serve_forever, daemon=True)
        thread.start()
        try:
            params = StdioServerParameters(
                command=sys.executable,
                args=["-m", "deep_research_mcp.mcp_server"],
                env={
                    "HOME": str(tmp_path),
                    "RESEARCH_PROVIDER": "gemini",
                    "RESEARCH_API_KEY": "loopback-only-key",
                    "RESEARCH_BASE_URL": f"http://127.0.0.1:{http.server_port}",
                },
                cwd=Path(__file__).resolve().parents[1],
            )
            async with asyncio.timeout(60), stdio_client(params) as (reader, writer):
                async with ClientSession(reader, writer) as session:
                    await session.initialize()
                    started = time.monotonic()
                    async with asyncio.timeout(38 if case == "stalled" else 10):
                        response = await session.call_tool(
                            "deep_research", {"query": "Example"}
                        )
                    elapsed = time.monotonic() - started
                    release.set()
        finally:
            release.set()
            http.shutdown()
            thread.join()

    path = "/v1beta/interactions"
    assert calls == [("POST", path)] + (
        [("GET", f"{path}/job-29")] if case == "completed" else []
    )
    assert not response.isError
    data = response.structuredContent
    assert data is not None
    text = "\n".join(item.text for item in response.content if item.type == "text")
    assert json.loads(text) == data
    assert "private-body-marker" not in text
    assert "private-header-marker" not in text
    if case == "completed":
        assert data["status"] == "completed"
        assert data["task_id"] == "default:job-29"
        assert data["final_report"] == report
        return
    assert data["status"] == "failed"
    assert data["task_id"] is None
    message = data["message"]
    if case == "stalled":
        assert data["error_code"] == "startup_timeout"
        # Exercise the production 30s budget, not the polling timeout.
        assert elapsed >= 29
    elif case == "missing-id":
        assert message == "Gemini did not return a research task ID"
    else:
        assert data["error_code"] == "rate_limited"
        assert "gemini" in message.lower() and "429" in message
        if retry_after == "17":
            assert "17 seconds" in message.lower() and "retry" in message.lower()
        elif retry_after and retry_after.endswith("GMT"):
            assert retry_after in message and "retry" in message.lower()
        else:
            assert "seconds" not in message.lower()
