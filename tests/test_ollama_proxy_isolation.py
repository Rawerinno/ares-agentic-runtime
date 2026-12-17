"""Regression coverage for the local-only transport's proxy policy."""

from urllib import request

import pytest

from ares.intelligence.ollama_transport import OllamaLocalTransport


@pytest.mark.parametrize("host", ["127.0.0.1", "::1"])
def test_local_transport_ignores_environment_proxies(
    monkeypatch: pytest.MonkeyPatch, host: str
) -> None:
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:8888")
    monkeypatch.setenv("no_proxy", "")

    def unexpected_proxy_discovery() -> dict[str, str]:
        pytest.fail("Local transport must not discover environment proxies")

    monkeypatch.setattr(request, "getproxies", unexpected_proxy_discovery)
    OllamaLocalTransport(host=host)
