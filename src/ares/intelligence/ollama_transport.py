"""Local-only Ollama transport with bounded reads and a real socket timeout."""

import ipaddress
import json
from time import monotonic
from typing import cast
from urllib.error import HTTPError, URLError
from urllib.request import HTTPHandler, HTTPRedirectHandler, ProxyHandler, Request, build_opener

from ares.intelligence.transport import ProviderTransportError, RequestLimits


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


def _require_local_model(content: bytes, model: str) -> None:
    try:
        data: object = json.loads(content, object_pairs_hook=_unique_object)
    except (ValueError, RecursionError) as exc:
        raise ProviderTransportError("ollama_invalid_metadata") from exc
    if not isinstance(data, dict):
        raise ProviderTransportError("ollama_invalid_metadata")
    models = cast(dict[str, object], data).get("models")
    if not isinstance(models, list):
        raise ProviderTransportError("ollama_invalid_metadata")
    matches = 0
    for item in cast(list[object], models):
        if not isinstance(item, dict):
            raise ProviderTransportError("ollama_invalid_metadata")
        entry = cast(dict[str, object], item)
        name = entry.get("name")
        if not isinstance(name, str) or entry.get("model", name) != name:
            raise ProviderTransportError("ollama_invalid_metadata")
        if name != model:
            continue
        matches += 1
        for key in ("remote_host", "remote_model"):
            if entry.get(key, "") != "":
                raise ProviderTransportError("ollama_cloud_model_rejected")
    if matches != 1:
        raise ProviderTransportError("ollama_model_not_verified")


class _RejectRedirects(HTTPRedirectHandler):
    def redirect_request(  # type: ignore[override]
        self, req: Request, fp: object, code: int, msg: str, headers: object, newurl: str
    ) -> None:
        return None


class OllamaLocalTransport:
    """Connect only to a literal loopback address, never use proxies or follow redirects."""

    def __init__(self, port: int = 11434, host: str = "127.0.0.1") -> None:
        try:
            address = ipaddress.ip_address(host)
        except ValueError as exc:
            raise ValueError("Ollama host must be a numeric loopback IP") from exc
        if not address.is_loopback:
            raise ValueError("Ollama must be hosted on loopback")
        if not 1 <= port <= 65535:
            raise ValueError("Invalid Ollama port")
        netloc = f"[{address}]" if address.version == 6 else str(address)
        self._url = f"http://{netloc}:{port}/api/generate"
        self._tags_url = f"http://{netloc}:{port}/api/tags"
        self._opener = build_opener(ProxyHandler({}), HTTPHandler(), _RejectRedirects())

    def request(self, payload: bytes, *, limits: RequestLimits) -> bytes:
        """Apply socket timeout and enforce a cap while reading response bytes.

        The monotonic budget is checked between reads and on completion.
        A blocking urllib read may overrun it; this is not a hard deadline.
        """
        # Reject explicit cloud selectors before any HTTP request is made.
        try:
            request_data = json.loads(payload, object_pairs_hook=_unique_object)
        except (ValueError, RecursionError) as exc:
            raise ProviderTransportError("ollama_invalid_payload") from exc
        if not isinstance(request_data, dict):
            raise ProviderTransportError("ollama_invalid_payload")
        model = cast(dict[str, object], request_data).get("model")
        if not isinstance(model, str) or not model.strip():
            raise ProviderTransportError("ollama_invalid_payload")
        selectors = model.strip().lower().rsplit("/", 1)[-1].split(":")
        if any(tag == "cloud" or tag.endswith("-cloud") for tag in selectors[1:]):
            raise ProviderTransportError("ollama_cloud_model_rejected")
        deadline = monotonic() + limits.timeout_seconds
        metadata = self._read(Request(self._tags_url), deadline, 1024 * 1024)
        _require_local_model(metadata, model)
        req = Request(
            self._url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        return self._read(req, deadline, limits.max_response_bytes)

    def _read(self, req: Request, deadline: float, max_bytes: int) -> bytes:
        timeout = deadline - monotonic()
        if timeout <= 0:
            raise ProviderTransportError("ollama_deadline_exceeded")
        try:
            with self._opener.open(req, timeout=timeout) as response:
                if response.status != 200:
                    raise ProviderTransportError("ollama_http_error")
                chunks: list[bytes] = []
                remaining = max_bytes + 1
                while remaining > 0:
                    if monotonic() >= deadline:
                        raise ProviderTransportError("ollama_deadline_exceeded")
                    piece = response.read(min(remaining, 4096))
                    if not piece:
                        break
                    chunks.append(piece)
                    remaining -= len(piece)
                content = b"".join(chunks)
                if monotonic() >= deadline:
                    raise ProviderTransportError("ollama_deadline_exceeded")
        except (HTTPError, URLError, TimeoutError, OSError) as exc:
            raise ProviderTransportError("ollama_connection_failed") from exc
        if len(content) > max_bytes:
            raise ProviderTransportError("provider_response_too_large")
        return content
