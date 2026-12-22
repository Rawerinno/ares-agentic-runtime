"""Local HTTP transport: redirect, oversize and connection failure tests."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from time import sleep
from typing import ClassVar

import pytest

from ares.intelligence.ollama_transport import OllamaLocalTransport
from ares.intelligence.transport import ProviderTransportError, RequestLimits


class Handler(BaseHTTPRequestHandler):
    scenario: ClassVar[str] = "normal"

    def do_GET(self) -> None:
        payload = b'{"models":[{"name":"llama3.2:3b","model":"llama3.2:3b"}]}'
        self.send_response(200)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self) -> None:
        body = b"ok"
        status = 200
        if self.scenario == "redirect":
            status = 302
            body = b"redirect"
        elif self.scenario == "oversize":
            body = b"x" * 65
        elif self.scenario == "http_error":
            status = 503
        elif self.scenario == "partial":
            body = b"partial"
        self.send_response(status)
        if status == 302:
            self.send_header("Location", "http://example.invalid/")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.scenario == "delayed":
            sleep(0.15)
        if self.scenario == "partial":
            self.wfile.write(body[:2])
            self.wfile.flush()
            sleep(0.15)
            self.wfile.write(body[2:])
        else:
            self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


@pytest.mark.parametrize(
    ("scenario", "expected"),
    [
        ("normal", None),
        ("redirect", "ollama_connection_failed"),
        ("oversize", "provider_response_too_large|ollama_connection_failed"),
        ("http_error", "ollama_connection_failed"),
        ("partial", None),
    ],
)
def test_local_http_fail_closed(scenario: str, expected: str | None) -> None:
    class ScenarioHandler(Handler):
        pass

    ScenarioHandler.scenario = scenario
    server = ThreadingHTTPServer(("127.0.0.1", 0), ScenarioHandler)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        port = server.server_address[1]
        assert isinstance(port, int)
        transport = OllamaLocalTransport(port=port)
        if expected is None:
            result = transport.request(
                b'{"model":"llama3.2:3b"}', limits=RequestLimits(max_response_bytes=64)
            )
            assert result == (b"partial" if scenario == "partial" else b"ok")
        else:
            # Windows can abort an oversized response before it is fully read.
            # Both outcomes are fail-closed; neither returns untrusted bytes.
            with pytest.raises(ProviderTransportError, match=expected):
                transport.request(
                    b'{"model":"llama3.2:3b"}', limits=RequestLimits(max_response_bytes=64)
                )
    finally:
        server.shutdown()
        worker.join(timeout=5)
        server.server_close()


def test_non_loopback_host_rejected() -> None:
    with pytest.raises(ValueError, match="loopback"):
        OllamaLocalTransport(host="8.8.8.8")
    with pytest.raises(ValueError, match="loopback"):
        OllamaLocalTransport(host="example.invalid")


def test_silent_body_exceeding_budget_rejected() -> None:
    class SlowHandler(Handler):
        scenario: ClassVar[str] = "delayed"

    server = ThreadingHTTPServer(("127.0.0.1", 0), SlowHandler)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        port = server.server_address[1]
        assert isinstance(port, int)
        # Scheduling can exhaust the total deadline before the body read starts.
        # Both paths must fail closed; neither may return the delayed response.
        with pytest.raises(
            ProviderTransportError, match=r"^ollama_(connection_failed|deadline_exceeded)$"
        ):
            OllamaLocalTransport(port=port).request(
                b'{"model":"llama3.2:3b"}', limits=RequestLimits(timeout_seconds=0.02)
            )
    finally:
        server.shutdown()
        worker.join(timeout=5)
        server.server_close()


def test_elapsed_budget_rejects_slow_partial_response() -> None:
    class SlowPartialHandler(Handler):
        scenario: ClassVar[str] = "partial"

    server = ThreadingHTTPServer(("127.0.0.1", 0), SlowPartialHandler)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        port = server.server_address[1]
        assert isinstance(port, int)
        with pytest.raises(ProviderTransportError, match=r"deadline_exceeded|connection_failed"):
            OllamaLocalTransport(port=port).request(
                b'{"model":"llama3.2:3b"}', limits=RequestLimits(timeout_seconds=0.1)
            )
    finally:
        server.shutdown()
        worker.join(timeout=5)
        server.server_close()


@pytest.mark.parametrize(
    "payload",
    [
        b'{"model":"gemma4:cloud","prompt":"private"}',
        b'{"model":"gpt-oss:20b-cloud"}',
        b'{"model":"gpt-oss:20b:cloud"}',
        b'{"model":"gpt-oss:cloud:20b"}',
        b'{"model":"namespace/model:CLOUD"}',
    ],
)
def test_explicit_cloud_rejected_before_http(payload: bytes) -> None:
    transport = OllamaLocalTransport()
    with pytest.raises(ProviderTransportError, match=r"^ollama_cloud_model_rejected$"):
        transport.request(payload, limits=RequestLimits())


@pytest.mark.parametrize("payload", [b"{}", b"[]", b"invalid", b'{"model":null}'])
def test_invalid_payload_rejected_before_http(payload: bytes) -> None:
    with pytest.raises(ProviderTransportError, match=r"^ollama_invalid_payload$"):
        OllamaLocalTransport().request(payload, limits=RequestLimits())


@pytest.mark.parametrize(
    "payload",
    [
        b'{"model":"gemma4:cloud","model":"llama3.2:3b"}',
        b'{"model":"llama3.2:3b","model":"gemma4:cloud"}',
        b'{"model":"llama3.2:3b","model":"llama3.2:3b"}',
        rb'{"model":"llama3.2:3b","\u006dodel":"llama3.2:3b"}',
        b'{"model":"llama3.2:3b","options":{"seed":1,"seed":2}}',
    ],
)
def test_duplicate_json_keys_rejected_before_http(
    payload: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unexpected_open(*args: object, **kwargs: object) -> None:
        pytest.fail("invalid payload reached HTTP")

    monkeypatch.setattr("urllib.request.OpenerDirector.open", unexpected_open)
    with pytest.raises(ProviderTransportError, match=r"^ollama_invalid_payload$"):
        OllamaLocalTransport().request(payload, limits=RequestLimits())


@pytest.mark.parametrize(
    ("metadata", "error"),
    [
        (b'{"models":[]}', "ollama_model_not_verified"),
        (b'{"models":null}', "ollama_invalid_metadata"),
        (
            b'{"models":[{"name":"llama3.2:3b","model":"different"}]}',
            "ollama_invalid_metadata",
        ),
        (b"x" * (1024 * 1024 + 1), "provider_response_too_large|ollama_connection_failed"),
        (b'{"models":[],"models":[]}', "ollama_invalid_metadata"),
        (
            b'{"models":[{"name":"llama3.2:3b","remote_host":"https://example.invalid"}]}',
            "ollama_cloud_model_rejected",
        ),
        (
            b'{"models":[{"name":"llama3.2:3b","remote_model":"remote"}]}',
            "ollama_cloud_model_rejected",
        ),
        (
            b'{"models":[{"name":"llama3.2:3b"},{"name":"llama3.2:3b"}]}',
            "ollama_model_not_verified",
        ),
    ],
    ids=[
        "missing-model",
        "invalid-model-list",
        "inconsistent-identity",
        "oversized-metadata",
        "duplicate-json-key",
        "remote-host",
        "remote-model",
        "ambiguous-model",
    ],
)
def test_metadata_rejection_prevents_prompt(metadata: bytes, error: str) -> None:
    posts: list[str] = []

    class MetadataHandler(Handler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Length", str(len(metadata)))
            self.end_headers()
            self.wfile.write(metadata)

        def do_POST(self) -> None:
            posts.append(self.path)
            super().do_POST()

    server = ThreadingHTTPServer(("127.0.0.1", 0), MetadataHandler)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        port = server.server_address[1]
        assert isinstance(port, int)
        with pytest.raises(ProviderTransportError, match=error):
            OllamaLocalTransport(port=port).request(
                b'{"model":"llama3.2:3b","prompt":"private"}', limits=RequestLimits()
            )
        assert not posts
    finally:
        server.shutdown()
        worker.join(timeout=5)
        server.server_close()


def test_metadata_consumes_generation_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = 0.0
    methods: list[str] = []

    class MetadataResponse:
        status = 200

        def __enter__(self) -> "MetadataResponse":
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def read(self, size: int) -> bytes:
            nonlocal clock
            clock = 2.0
            return b'{"models":[{"name":"llama3.2:3b"}]}'

    def open_metadata(
        self: object, req: object, *args: object, **kwargs: object
    ) -> MetadataResponse:
        from urllib.request import Request

        assert isinstance(req, Request)
        methods.append(req.get_method())
        assert req.data is None
        return MetadataResponse()

    monkeypatch.setattr("ares.intelligence.ollama_transport.monotonic", lambda: clock)
    transport = OllamaLocalTransport()
    monkeypatch.setattr("urllib.request.OpenerDirector.open", open_metadata)
    with pytest.raises(ProviderTransportError, match=r"^ollama_deadline_exceeded$"):
        transport.request(
            b'{"model":"llama3.2:3b","prompt":"private"}', limits=RequestLimits(timeout_seconds=1)
        )
    assert methods == ["GET"]
