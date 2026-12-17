"""Regression coverage for the local-only transport's proxy policy."""

from urllib.request import ProxyHandler

import pytest

from ares.intelligence.ollama_transport import OllamaLocalTransport


@pytest.mark.parametrize("host", ["127.0.0.1", "::1"])
def test_local_transport_ignores_environment_proxies(
    monkeypatch: pytest.MonkeyPatch, host: str
) -> None:
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:8888")
    monkeypatch.setenv("no_proxy", "")
    transport = OllamaLocalTransport(host=host)
    handlers = transport._opener.handlers  # pyright: ignore[reportPrivateUsage]
    assert not any(isinstance(handler, ProxyHandler) for handler in handlers)
