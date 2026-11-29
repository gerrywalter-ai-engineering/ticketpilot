"""Adapter gegen einen In-Process-HTTP-Mock (httpx2.MockTransport).

Prüft, was wirklich über die Leitung ginge: URL, Header, Body, Fehler-Mapping.
Es wird nie ein Socket geöffnet (siehe tests/unit/conftest.py).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx2
import pytest

from llm_gateway.adapters.openai_compat import OpenAICompatAdapter, build_adapter
from llm_gateway.config import GatewayConfig
from llm_gateway.errors import ProviderError
from llm_gateway.types import ToolSpec

MSG = [{"role": "user", "content": "x"}]


def completion(content: str | None = "hi", tool_calls: list[dict[str, Any]] | None = None,
               usage_extra: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "id": "x", "object": "chat.completion", "created": 0, "model": "m",
        "choices": [{
            "index": 0, "finish_reason": "stop",
            "message": {"role": "assistant", "content": content, "tool_calls": tool_calls},
        }],
        "usage": {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15,
                  **(usage_extra or {})},
    }


@dataclass
class Recorder:
    responder: Callable[[httpx2.Request], httpx2.Response]
    requests: list[httpx2.Request] = field(default_factory=list)

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return self.responder(request)

    @property
    def body(self) -> dict[str, Any]:
        return json.loads(self.requests[-1].content)  # type: ignore[no-any-return]

    @property
    def url(self) -> str:
        return str(self.requests[-1].url)


def make(config: GatewayConfig, provider: str,
         responder: Callable[[httpx2.Request], httpx2.Response]) -> tuple[OpenAICompatAdapter, Recorder]:
    rec = Recorder(responder)
    client = httpx2.Client(transport=httpx2.MockTransport(rec))
    return build_adapter(config.providers[provider], http_client=client), rec


def respond(status: int = 200, body: dict[str, Any] | None = None
            ) -> Callable[[httpx2.Request], httpx2.Response]:
    return lambda _r: httpx2.Response(status, json=body if body is not None else completion())


@pytest.fixture(autouse=True)
def keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-test")
    for var in ("OLLAMA_BASE_URL", "LIZARD_BASE_URL", "LIZARD_CATERPILLAR_BASE_URL"):
        monkeypatch.delenv(var, raising=False)


def test_openai_reasoning_model_no_temperature_and_max_completion_tokens(
    config: GatewayConfig,
) -> None:
    a, rec = make(config, "openai", respond(body=completion("hallo")))
    r = a.chat(config.models["gpt-large"], MSG, tools=None, response_format=None,
               temperature=0.0, max_tokens=50, timeout_s=5)
    assert rec.url == "https://api.openai.com/v1/chat/completions"
    assert rec.body["model"] == "gpt-5"
    assert "temperature" not in rec.body
    assert rec.body["max_completion_tokens"] == 50
    assert rec.requests[0].headers["authorization"] == "Bearer sk-test"
    assert r.text == "hallo"
    assert (r.usage.input_tokens, r.usage.output_tokens) == (12, 3)


def test_openrouter_sends_provider_preferences_and_reads_cost(config: GatewayConfig) -> None:
    a, rec = make(config, "openrouter", respond(body=completion(usage_extra={"cost": 0.00042})))
    r = a.chat(config.models["or-gpt-mini"], MSG, tools=None, response_format=None,
               temperature=None, max_tokens=None, timeout_s=5)
    assert rec.url == "https://openrouter.ai/api/v1/chat/completions"
    assert rec.body["model"] == "openai/gpt-5-mini"
    assert rec.body["provider"] == {"only": ["openai"], "data_collection": "deny",
                                    "allow_fallbacks": False}
    assert rec.body["usage"] == {"include": True}
    assert rec.requests[0].headers["x-title"] == "TicketPilot"
    assert r.cost_usd == pytest.approx(0.00042)


def test_ollama_native_tools_and_temperature(config: GatewayConfig) -> None:
    body = completion(None, tool_calls=[{
        "id": "t1", "type": "function",
        "function": {"name": "lookup", "arguments": '{"q": "sso"}'},
    }])
    a, rec = make(config, "ollama", respond(body=body))
    tool = ToolSpec("lookup", "Suche", {"type": "object", "properties": {"q": {"type": "string"}}})
    r = a.chat(config.models["ollama-tools"], MSG, tools=[tool],
               response_format={"type": "json_object"}, temperature=0.0, max_tokens=10,
               timeout_s=5)
    assert rec.url == "http://127.0.0.1:11434/v1/chat/completions"
    assert rec.body["temperature"] == 0.0
    assert rec.body["max_tokens"] == 10
    assert rec.body["response_format"] == {"type": "json_object"}
    assert rec.body["tools"][0]["function"]["name"] == "lookup"
    assert r.tool_calls[0].arguments == {"q": "sso"}


@pytest.mark.parametrize(
    ("provider", "model", "port"),
    [("lizard", "lizard-default", 8013), ("lizard_caterpillar", "lizard-caterpillar", 8014)],
)
def test_lizard_engines_use_openai_protocol(config: GatewayConfig, provider: str, model: str,
                                            port: int) -> None:
    def responder(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/models"):
            return httpx2.Response(200, json={"object": "list", "data": [
                {"id": "m1", "object": "model", "created": 0, "owned_by": "lizard"}]})
        return httpx2.Response(200, json=completion("lizard"))

    a, rec = make(config, provider, responder)
    r = a.chat(config.models[model], MSG, tools=None, response_format=None, temperature=0.0,
               max_tokens=None, timeout_s=5)
    assert rec.url == f"http://127.0.0.1:{port}/v1/chat/completions"
    assert r.text == "lizard"


def test_malformed_tool_arguments_kept_raw(config: GatewayConfig) -> None:
    body = completion(None, tool_calls=[{
        "id": "t1", "type": "function", "function": {"name": "lookup", "arguments": "{kaputt"},
    }])
    a, _ = make(config, "ollama", respond(body=body))
    r = a.chat(config.models["ollama-tools"], MSG, tools=None, response_format=None,
               temperature=None, max_tokens=None, timeout_s=5)
    assert r.tool_calls[0].arguments == {"_raw": "{kaputt"}


@pytest.mark.parametrize(
    ("status", "retryable"), [(429, True), (500, True), (503, True), (400, False), (401, False)]
)
def test_http_errors_mapped(config: GatewayConfig, status: int, retryable: bool) -> None:
    a, _ = make(config, "openai", respond(status, {"error": {"message": "nope"}}))
    with pytest.raises(ProviderError) as exc:
        a.chat(config.models["gpt-mini"], MSG, tools=None, response_format=None,
               temperature=None, max_tokens=None, timeout_s=5)
    assert exc.value.retryable is retryable
    assert exc.value.status == status


def test_connection_refused_is_retryable(config: GatewayConfig) -> None:
    def refuse(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused", request=request)

    a, _ = make(config, "lizard", refuse)
    with pytest.raises(ProviderError) as exc:
        a.chat(config.models["lizard-default"], MSG, tools=None, response_format=None,
               temperature=None, max_tokens=None, timeout_s=5)
    assert exc.value.retryable
    assert exc.value.reason.startswith("connection_error")


def test_timeout_is_retryable(config: GatewayConfig) -> None:
    def slow(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("slow", request=request)

    a, _ = make(config, "openai", slow)
    with pytest.raises(ProviderError, match="timeout") as exc:
        a.chat(config.models["gpt-mini"], MSG, tools=None, response_format=None,
               temperature=None, max_tokens=None, timeout_s=5)
    assert exc.value.retryable


def test_missing_api_key_is_non_retryable(config: GatewayConfig,
                                          monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY")
    a = build_adapter(config.providers["openai"])
    with pytest.raises(ProviderError, match="missing_api_key") as exc:
        a.chat(config.models["gpt-mini"], [], tools=None, response_format=None,
               temperature=None, max_tokens=None, timeout_s=5)
    assert not exc.value.retryable


def test_embeddings_sorted_by_index(config: GatewayConfig) -> None:
    body = {
        "object": "list", "model": "nomic-embed-text",
        "data": [{"object": "embedding", "index": 1, "embedding": [2.0]},
                 {"object": "embedding", "index": 0, "embedding": [1.0]}],
        "usage": {"prompt_tokens": 4, "total_tokens": 4},
    }
    a, rec = make(config, "ollama", respond(body=body))
    vectors, usage = a.embed(config.models["ollama-embed"], ["a", "b"], timeout_s=5)
    assert rec.url == "http://127.0.0.1:11434/v1/embeddings"
    assert vectors == [[1.0], [2.0]]
    assert usage.input_tokens == 4


def test_model_auto_resolves_from_models_endpoint_once(config: GatewayConfig) -> None:
    def responder(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/models"):
            return httpx2.Response(200, json={"object": "list", "data": [
                {"id": "llama-3.2-3b-instruct", "object": "model", "created": 0, "owned_by": "lizard"},
            ]})
        return httpx2.Response(200, json=completion("ok"))

    a, rec = make(config, "lizard", responder)
    assert config.models["lizard-default"].resolved_model() == "auto"
    for _ in range(2):
        r = a.chat(config.models["lizard-default"], MSG, tools=None, response_format=None,
                   temperature=None, max_tokens=None, timeout_s=5)
    assert rec.body["model"] == "llama-3.2-3b-instruct"
    assert r.model_name == "llama-3.2-3b-instruct"
    assert [q.url.path for q in rec.requests].count("/v1/models") == 1  # gecacht


def test_model_auto_without_loaded_model(config: GatewayConfig) -> None:
    a, _ = make(config, "lizard", respond(body={"object": "list", "data": []}))
    with pytest.raises(ProviderError, match="no_model_loaded"):
        a.chat(config.models["lizard-default"], MSG, tools=None, response_format=None,
               temperature=None, max_tokens=None, timeout_s=5)


def test_caterpillar_always_gets_temperature_zero(config: GatewayConfig) -> None:
    def responder(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/models"):
            return httpx2.Response(200, json={"object": "list", "data": [
                {"id": "m1", "object": "model", "created": 0, "owned_by": "caterpillar"}]})
        return httpx2.Response(200, json=completion("ok"))

    a, rec = make(config, "lizard_caterpillar", responder)
    for requested in (0.7, None):
        a.chat(config.models["lizard-caterpillar"], MSG, tools=None, response_format=None,
               temperature=requested, max_tokens=None, timeout_s=5)
        assert rec.body["temperature"] == 0.0


def test_openai_sends_reasoning_effort_and_returns_finish_reason(config: GatewayConfig) -> None:
    body = completion("")
    body["choices"][0]["finish_reason"] = "length"
    a, rec = make(config, "openai", respond(body=body))
    r = a.chat(config.models["gpt-mini"], MSG, tools=None, response_format=None,
               temperature=None, max_tokens=200, timeout_s=5)
    assert rec.body["reasoning_effort"] == "minimal"
    assert r.finish_reason == "length"


def test_openrouter_reasoning_effort_keeps_provider_preferences(config: GatewayConfig) -> None:
    a, rec = make(config, "openrouter", respond())
    a.chat(config.models["or-gpt-large"], MSG, tools=None, response_format=None,
           temperature=None, max_tokens=None, timeout_s=5)
    assert rec.body["reasoning"] == {"effort": "low"}
    assert rec.body["provider"]["only"] == ["openai"]
    assert "reasoning_effort" not in rec.body


def test_local_models_get_no_reasoning_effort(config: GatewayConfig) -> None:
    a, rec = make(config, "ollama", respond())
    a.chat(config.models["ollama-small"], MSG, tools=None, response_format=None,
           temperature=0.0, max_tokens=None, timeout_s=5)
    assert "reasoning_effort" not in rec.body


def test_vllm_uses_json_schema_guided_decoding(config: GatewayConfig) -> None:
    a, rec = make(config, "vllm", respond(body=completion('{"ok": true}')))
    rf = {"type": "json_schema", "json_schema": {"name": "X", "schema": {"type": "object"}}}
    a.chat(config.models["vllm-qwen14b"], MSG, tools=None, response_format=rf,
           temperature=0.2, max_tokens=100, timeout_s=5)
    assert rec.url == "http://127.0.0.1:8000/v1/chat/completions"
    assert rec.body["model"] == "Qwen/Qwen2.5-14B-Instruct-AWQ"
    assert rec.body["response_format"]["type"] == "json_schema"
    assert rec.body["max_tokens"] == 100 and rec.body["temperature"] == 0.2
