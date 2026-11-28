from __future__ import annotations

from collections.abc import Callable

import pytest
from pydantic import BaseModel

from llm_gateway.config import GatewayConfig
from llm_gateway.errors import AllProvidersFailed, ProviderError
from llm_gateway.router import Gateway
from llm_gateway.types import ToolCall, ToolSpec
from tests.conftest import FakeAdapter, ok

MSG = [{"role": "user", "content": "hi"}]

REFUND_TOOL = ToolSpec(
    name="issue_refund",
    description="Rückerstattung",
    parameters={
        "type": "object",
        "properties": {"invoice_id": {"type": "string"}, "amount": {"type": "number"}},
        "required": ["invoice_id", "amount"],
    },
)


class Triage(BaseModel):
    category: str
    priority: int


def gw(config: GatewayConfig, fakes: dict[str, FakeAdapter], profile: str = "cloud",
       sleep: Callable[[float], None] = lambda _s: None) -> Gateway:
    return Gateway(config, profile, adapters=dict(fakes), sleep=sleep)


# --- Fallback & Retries ------------------------------------------------------------


def test_primary_success_no_fallback(config: GatewayConfig, fakes: dict[str, FakeAdapter]) -> None:
    fakes["openai"].script = [ok("hallo")]
    resp = gw(config, fakes).chat("triage", MSG)
    assert resp.text == "hallo"
    assert resp.provider == "openai"
    assert not resp.fell_back
    assert fakes["openrouter"].calls == []


def test_retryable_error_is_retried_on_same_model(
    config: GatewayConfig, fakes: dict[str, FakeAdapter]
) -> None:
    sleeps: list[float] = []
    fakes["openai"].script = [
        ProviderError("openai", "rate_limited", retryable=True, status=429),
        ProviderError("openai", "timeout", retryable=True),
        ok("drei"),
    ]
    resp = gw(config, fakes, sleep=sleeps.append).chat("triage", MSG)
    assert resp.provider == "openai"
    assert len(fakes["openai"].calls) == 3
    assert sleeps == [0.5, 1.0]  # exponentielles Backoff


def test_falls_back_to_openrouter_after_retries_exhausted(
    config: GatewayConfig, fakes: dict[str, FakeAdapter]
) -> None:
    fakes["openai"].script = [ProviderError("openai", "server_error_503", retryable=True)] * 3
    fakes["openrouter"].script = [ok("vom fallback", cost_usd=0.0012)]
    resp = gw(config, fakes).chat("agent", MSG)
    assert resp.provider == "openrouter"
    assert resp.model == "openai/gpt-5"
    assert resp.fell_back
    assert [a.outcome for a in resp.attempts] == ["error", "ok"]
    assert resp.cost_usd == pytest.approx(0.0012)  # von OpenRouter gemeldete Kosten


def test_non_retryable_error_skips_immediately(
    config: GatewayConfig, fakes: dict[str, FakeAdapter]
) -> None:
    fakes["openai"].script = [ProviderError("openai", "missing_api_key", retryable=False)]
    fakes["openrouter"].script = [ok()]
    resp = gw(config, fakes).chat("triage", MSG)
    assert len(fakes["openai"].calls) == 1
    assert resp.attempts[0].reason == "missing_api_key"
    assert resp.provider == "openrouter"


def test_all_providers_failed(config: GatewayConfig, fakes: dict[str, FakeAdapter]) -> None:
    fakes["openai"].script = [ProviderError("openai", "http_401", retryable=False)]
    fakes["openrouter"].script = [ProviderError("openrouter", "http_402", retryable=False)]
    with pytest.raises(AllProvidersFailed) as exc:
        gw(config, fakes).chat("triage", MSG)
    assert [a.model_key for a in exc.value.attempts] == ["gpt-mini", "or-gpt-mini"]


def test_offline_chain_lizard_then_caterpillar_then_ollama(
    config: GatewayConfig, fakes: dict[str, FakeAdapter]
) -> None:
    down = ProviderError("lizard", "connection_error", retryable=True)
    fakes["lizard"].script = [down] * 3
    fakes["lizard_caterpillar"].script = [
        ProviderError("lizard_caterpillar", "connection_error", retryable=True)
    ] * 3
    fakes["ollama"].script = [ok("lokal")]
    resp = gw(config, fakes, "offline").chat("agent", MSG)
    assert resp.provider == "ollama"
    assert [a.model_key for a in resp.attempts] == [
        "lizard-default", "lizard-caterpillar", "ollama-tools",
    ]
    assert resp.cost_usd == 0.0


# --- Circuit Breaker -------------------------------------------------------------


def test_circuit_breaker_skips_failing_provider(
    config: GatewayConfig, fakes: dict[str, FakeAdapter]
) -> None:
    now = [0.0]
    g = Gateway(config, "cloud", adapters=dict(fakes), sleep=lambda _s: None,
                clock=lambda: now[0])
    hard = ProviderError("openai", "http_500", retryable=False)
    fakes["openai"].script = [hard, hard, hard]
    fakes["openrouter"].script = [ok(), ok(), ok(), ok()]
    for _ in range(3):
        g.chat("triage", MSG)
    # Vierter Aufruf: OpenAI ist offen und wird gar nicht erst angefragt.
    resp = g.chat("triage", MSG)
    assert resp.attempts[0].outcome == "skipped"
    assert resp.attempts[0].reason == "circuit_open"
    assert len(fakes["openai"].calls) == 3
    # Nach dem Cooldown wird OpenAI wieder probiert.
    now[0] += 31
    fakes["openai"].script = [ok("wieder da")]
    assert g.chat("triage", MSG).provider == "openai"


# --- Temperatur & Parameter ------------------------------------------------------


def test_temperature_passed_through_to_adapter(
    config: GatewayConfig, fakes: dict[str, FakeAdapter]
) -> None:
    fakes["ollama"].script = [ok()]
    gw(config, fakes, "offline").chat("triage", MSG, temperature=0.3)
    assert fakes["ollama"].calls[0]["temperature"] == 0.3


def test_tools_and_schema_together_rejected(
    config: GatewayConfig, fakes: dict[str, FakeAdapter]
) -> None:
    with pytest.raises(ValueError):
        gw(config, fakes).chat("agent", MSG, tools=[REFUND_TOOL], response_schema=Triage)


# --- Strukturierte Ausgabe ---------------------------------------------------------


def test_structured_json_schema_mode_for_openai(
    config: GatewayConfig, fakes: dict[str, FakeAdapter]
) -> None:
    fakes["openai"].script = [ok('{"category": "billing", "priority": 2}')]
    resp = gw(config, fakes).chat("triage", MSG, response_schema=Triage)
    assert isinstance(resp.parsed, Triage)
    assert resp.parsed.category == "billing"
    rf = fakes["openai"].calls[0]["response_format"]
    assert rf["type"] == "json_schema"
    assert rf["json_schema"]["name"] == "Triage"


def test_structured_prompt_mode_for_lizard_adds_schema_instruction(
    config: GatewayConfig, fakes: dict[str, FakeAdapter]
) -> None:
    fakes["ollama"].script = [ProviderError("ollama", "connection_error", retryable=False)]
    fakes["lizard"].script = [ok('Klar!\n```json\n{"category": "login", "priority": 1}\n```')]
    resp = gw(config, fakes, "offline").chat("triage", MSG, response_schema=Triage)
    assert resp.parsed == Triage(category="login", priority=1)
    call = fakes["lizard"].calls[0]
    assert call["response_format"] is None
    assert "JSON-Schema" in call["messages"][0]["content"]


def test_structured_repair_retry_then_success(
    config: GatewayConfig, fakes: dict[str, FakeAdapter]
) -> None:
    fakes["openai"].script = [ok('{"category": "billing"}'), ok('{"category": "billing", "priority": 3}')]
    resp = gw(config, fakes).chat("triage", MSG, response_schema=Triage)
    assert resp.parsed == Triage(category="billing", priority=3)
    repair_msgs = fakes["openai"].calls[1]["messages"]
    assert "ungültig" in repair_msgs[-1]["content"]
    assert resp.usage.input_tokens == 20  # beide Aufrufe gezählt


def test_structured_failure_falls_back_to_next_model(
    config: GatewayConfig, fakes: dict[str, FakeAdapter]
) -> None:
    fakes["openai"].script = [ok("kein json"), ok("immer noch nicht")]
    fakes["openrouter"].script = [ok('{"category": "bug", "priority": 1}')]
    resp = gw(config, fakes).chat("triage", MSG, response_schema=Triage)
    assert resp.provider == "openrouter"
    assert resp.attempts[0].reason.startswith("structured:")


# --- Tool-Calling ------------------------------------------------------------------


def test_native_tool_calls_passed_through(
    config: GatewayConfig, fakes: dict[str, FakeAdapter]
) -> None:
    call = ToolCall(id="c1", name="issue_refund", arguments={"invoice_id": "INV-1", "amount": 20})
    fakes["openai"].script = [ok(None, tool_calls=[call])]  # type: ignore[arg-type]
    resp = gw(config, fakes).chat("agent", MSG, tools=[REFUND_TOOL])
    assert resp.tool_calling == "native"
    assert resp.tool_calls == [call]
    assert fakes["openai"].calls[0]["tools"] == [REFUND_TOOL]


def test_emulated_tool_calls_for_lizard(
    config: GatewayConfig, fakes: dict[str, FakeAdapter]
) -> None:
    fakes["lizard"].script = [
        ok('{"tool_calls": [{"name": "issue_refund", "arguments": {"invoice_id": "INV-7", "amount": 15}}]}')
    ]
    resp = gw(config, fakes, "offline").chat(
        "agent", [{"role": "system", "content": "Du bist Support."}, *MSG], tools=[REFUND_TOOL]
    )
    assert resp.tool_calling == "emulated"
    assert resp.tool_calls[0].name == "issue_refund"
    assert resp.tool_calls[0].arguments == {"invoice_id": "INV-7", "amount": 15}
    sent = fakes["lizard"].calls[0]
    assert sent["tools"] is None  # keine nativen Tools an lizard
    assert "issue_refund" in sent["messages"][0]["content"]


def test_emulated_invalid_args_repaired(
    config: GatewayConfig, fakes: dict[str, FakeAdapter]
) -> None:
    fakes["lizard"].script = [
        ok('{"tool_calls": [{"name": "issue_refund", "arguments": {"invoice_id": "INV-7"}}]}'),
        ok('{"tool_calls": [{"name": "issue_refund", "arguments": {"invoice_id": "INV-7", "amount": 9.5}}]}'),
    ]
    resp = gw(config, fakes, "offline").chat("agent", MSG, tools=[REFUND_TOOL])
    assert resp.tool_calls[0].arguments["amount"] == 9.5
    assert "amount" in fakes["lizard"].calls[1]["messages"][-1]["content"]


# --- Embeddings --------------------------------------------------------------------


def test_embed_uses_profile_embedding_model(
    config: GatewayConfig, fakes: dict[str, FakeAdapter]
) -> None:
    fakes["ollama"].vectors = [[0.1, 0.2], [0.3, 0.4]]
    resp = gw(config, fakes, "offline").embed(["a", "b"])
    assert resp.model_key == "ollama-embed"
    assert resp.vectors == [[0.1, 0.2], [0.3, 0.4]]
    assert resp.cost_usd == 0.0


def test_embed_cloud_cost(config: GatewayConfig, fakes: dict[str, FakeAdapter]) -> None:
    resp = gw(config, fakes).embed(["x"] * 1000)
    assert resp.model_key == "oai-embed-small"
    assert resp.cost_usd == pytest.approx(1000 * 0.02 / 1_000_000)
