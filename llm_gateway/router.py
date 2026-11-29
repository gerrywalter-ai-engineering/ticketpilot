"""Gateway: Rolle → Fallback-Kette → Adapter.

Ablauf pro Aufruf:
  1. Kette der Rolle aus dem aktiven Profil holen.
  2. Pro Modell: Circuit Breaker prüfen, Aufruf mit Retries (Timeout/429/5xx),
     bei Bedarf Tool-Calling emulieren bzw. Schema anhängen, Antwort parsen,
     bei ungültiger Antwort genau ein Reparatur-Versuch.
  3. Fehler → nächstes Modell. Alle fehlgeschlagen → AllProvidersFailed.
Jeder Versuch wird als Span (gen_ai.*) und als Attempt in der Antwort festgehalten.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from typing import Any, TypeVar

from opentelemetry.trace import Span, Status, StatusCode
from pydantic import BaseModel

from llm_gateway.adapters.base import Adapter
from llm_gateway.adapters.openai_compat import build_adapter
from llm_gateway.circuit import CircuitBreaker
from llm_gateway.config import GatewayConfig, ModelConfig, load_config
from llm_gateway.errors import (
    AllProvidersFailed,
    ConfigError,
    ProviderError,
    StructuredOutputError,
)
from llm_gateway.structured import parse_structured, response_format_for, schema_instruction
from llm_gateway.tool_emulation import parse_emulated, to_emulated_messages
from llm_gateway.tracing import get_tracer
from llm_gateway.types import (
    Attempt,
    EmbeddingResponse,
    LLMResponse,
    Message,
    RawResult,
    ToolCall,
    ToolSpec,
    Usage,
)

R = TypeVar("R")

REPAIR_PROMPT = (
    "Deine letzte Antwort war ungültig: {error}\n"
    "Antworte jetzt nur mit gültigem JSON im geforderten Format, ohne weiteren Text."
)


class Gateway:
    def __init__(
        self,
        config: GatewayConfig | None = None,
        profile: str | None = None,
        *,
        adapters: dict[str, Adapter] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.config = config or load_config()
        self.profile_name = profile or os.environ.get("LLM_PROFILE", "cloud")
        if self.profile_name not in self.config.profiles:
            raise ConfigError(
                f"Unbekanntes Profil '{self.profile_name}', "
                f"verfügbar: {sorted(self.config.profiles)}"
            )
        # Offline-Garantie wird beim Start geprüft, nicht erst beim ersten Aufruf.
        self.config.check_offline(self.profile_name)
        self._adapters: dict[str, Adapter] = dict(adapters or {})
        self._sleep = sleep
        self._clock = clock
        self.breaker = CircuitBreaker(self.config.defaults.circuit_breaker, clock=clock)

    @property
    def profile(self) -> Any:
        return self.config.profiles[self.profile_name]

    def chain(self, role: str) -> list[ModelConfig]:
        roles = self.profile.roles
        if role not in roles:
            raise ConfigError(f"Rolle '{role}' fehlt in Profil '{self.profile_name}'")
        return [self.config.models[key] for key in roles[role]]

    def adapter(self, provider_name: str) -> Adapter:
        if provider_name not in self._adapters:
            self._adapters[provider_name] = build_adapter(self.config.providers[provider_name])
        return self._adapters[provider_name]

    # --- Chat -------------------------------------------------------------------

    def chat(
        self,
        role: str,
        messages: list[Message],
        *,
        tools: list[ToolSpec] | None = None,
        response_schema: type[BaseModel] | None = None,
        temperature: float | None = 0.0,
        max_tokens: int | None = None,
        timeout_s: float | None = None,
    ) -> LLMResponse:
        if tools and response_schema:
            raise ValueError("tools und response_schema gleichzeitig werden nicht unterstützt")
        timeout = timeout_s or self.config.defaults.timeout_s
        attempts: list[Attempt] = []
        tracer = get_tracer()

        with tracer.start_as_current_span("llm_gateway.chat") as root:
            root.set_attribute("llm_gateway.role", role)
            root.set_attribute("llm_gateway.profile", self.profile_name)
            for model in self.chain(role):
                provider = model.provider
                if self.breaker.is_open(provider):
                    attempts.append(Attempt(model.key, provider, "skipped", "circuit_open"))
                    continue
                started = self._clock()
                with tracer.start_as_current_span("llm.chat") as span:
                    _set_request_attrs(span, model, provider)
                    try:
                        resp = self._chat_one(
                            model, messages, tools, response_schema, temperature,
                            max_tokens, timeout,
                        )
                    except (ProviderError, StructuredOutputError) as e:
                        reason = e.reason if isinstance(e, ProviderError) else f"structured: {e}"
                        latency = int((self._clock() - started) * 1000)
                        attempts.append(Attempt(model.key, provider, "error", reason, latency))
                        self.breaker.record_failure(provider)
                        span.set_status(Status(StatusCode.ERROR, reason))
                        span.set_attribute("llm_gateway.fallback_reason", reason)
                        continue
                    self.breaker.record_success(provider)
                    resp.latency_ms = int((self._clock() - started) * 1000)
                    attempts.append(Attempt(model.key, provider, "ok", "", resp.latency_ms))
                    resp.attempts = attempts
                    _set_response_attrs(span, resp)
                    root.set_attribute("llm_gateway.model_key", model.key)
                    root.set_attribute("llm_gateway.fell_back", resp.fell_back)
                    return resp
            root.set_status(Status(StatusCode.ERROR, "all_providers_failed"))
            raise AllProvidersFailed(role, attempts)

    def _chat_one(
        self,
        model: ModelConfig,
        messages: list[Message],
        tools: list[ToolSpec] | None,
        schema: type[BaseModel] | None,
        temperature: float | None,
        max_tokens: int | None,
        timeout: float,
    ) -> LLMResponse:
        adapter = self.adapter(model.provider)
        emulate = bool(tools) and not model.supports_tools
        send_msgs = list(messages)
        send_tools = tools
        response_format: dict[str, Any] | None = None

        if emulate:
            assert tools is not None
            send_msgs = to_emulated_messages(messages, tools)
            send_tools = None
            if model.structured != "prompt":
                response_format = {"type": "json_object"}
        if schema is not None:
            response_format = response_format_for(model.structured, schema)
            if model.structured != "json_schema":
                send_msgs = _with_system(send_msgs, schema_instruction(schema))

        def call(msgs: list[Message]) -> RawResult:
            return self._with_retries(
                lambda: adapter.chat(
                    model, msgs, tools=send_tools, response_format=response_format,
                    temperature=temperature, max_tokens=max_tokens, timeout_s=timeout,
                )
            )

        raw = call(send_msgs)
        model_name = raw.model_name or model.resolved_model()
        usage = Usage(raw.usage.input_tokens, raw.usage.output_tokens)
        cost = raw.cost_usd
        text: str | None = raw.text
        tool_calls: list[ToolCall] = raw.tool_calls
        parsed: BaseModel | None = None

        needs_parsing = emulate or schema is not None
        for repair in range(2):
            if not needs_parsing:
                break
            try:
                if emulate:
                    assert tools is not None
                    text, tool_calls = parse_emulated(raw.text, tools)
                else:
                    assert schema is not None
                    parsed = parse_structured(raw.text, schema)
                break
            except ValueError as e:
                if repair == 1:
                    raise StructuredOutputError(str(e)) from e
                send_msgs = [
                    *send_msgs,
                    {"role": "assistant", "content": raw.text or ""},
                    {"role": "user", "content": REPAIR_PROMPT.format(error=e)},
                ]
                raw = call(send_msgs)
                usage.input_tokens += raw.usage.input_tokens
                usage.output_tokens += raw.usage.output_tokens
                if raw.cost_usd is not None:
                    cost = (cost or 0.0) + raw.cost_usd

        if cost is None:
            cost = model.cost(usage.input_tokens, usage.output_tokens)

        return LLMResponse(
            text=text,
            tool_calls=tool_calls,
            parsed=parsed,
            usage=usage,
            cost_usd=cost,
            latency_ms=0,
            provider=model.provider,
            model=model_name,
            model_key=model.key,
            tool_calling="emulated" if emulate else ("native" if tools else "none"),
            finish_reason=raw.finish_reason,
        )

    # --- Embeddings ---------------------------------------------------------------

    def embed(self, texts: list[str], *, role: str = "embedding") -> EmbeddingResponse:
        attempts: list[Attempt] = []
        timeout = self.config.defaults.timeout_s
        with get_tracer().start_as_current_span("llm_gateway.embed") as span:
            span.set_attribute("llm_gateway.profile", self.profile_name)
            for model in self.chain(role):
                provider = model.provider
                if self.breaker.is_open(provider):
                    attempts.append(Attempt(model.key, provider, "skipped", "circuit_open"))
                    continue
                started = self._clock()
                try:
                    adapter = self.adapter(provider)
                    vectors, usage = self._with_retries(
                        lambda a=adapter, m=model: a.embed(m, texts, timeout_s=timeout)  # type: ignore[misc]
                    )
                except ProviderError as e:
                    attempts.append(Attempt(model.key, provider, "error", e.reason))
                    self.breaker.record_failure(provider)
                    continue
                self.breaker.record_success(provider)
                latency = int((self._clock() - started) * 1000)
                attempts.append(Attempt(model.key, provider, "ok", "", latency))
                span.set_attribute("gen_ai.request.model", model.resolved_model())
                return EmbeddingResponse(
                    vectors=vectors,
                    usage=usage,
                    cost_usd=model.cost(usage.input_tokens, 0),
                    provider=provider,
                    model=model.resolved_model(),
                    model_key=model.key,
                    attempts=attempts,
                )
            raise AllProvidersFailed(role, attempts)

    # --- Hilfen -------------------------------------------------------------------

    def _with_retries(self, fn: Callable[[], R]) -> R:
        retries = self.config.defaults.retries
        base = self.config.defaults.backoff_base_s
        for attempt in range(retries + 1):
            try:
                return fn()
            except ProviderError as e:
                if not e.retryable or attempt == retries:
                    raise
                self._sleep(base * (2**attempt))
        raise AssertionError("unreachable")


def _with_system(messages: list[Message], extra: str) -> list[Message]:
    if messages and messages[0].get("role") == "system":
        first = {**messages[0], "content": f"{messages[0].get('content', '')}\n\n{extra}"}
        return [first, *messages[1:]]
    return [{"role": "system", "content": extra}, *messages]


def _set_request_attrs(span: Span, model: ModelConfig, provider: str) -> None:
    span.set_attribute("gen_ai.operation.name", "chat")
    span.set_attribute("gen_ai.system", provider)
    span.set_attribute("gen_ai.request.model", model.resolved_model())
    span.set_attribute("llm_gateway.model_key", model.key)


def _set_response_attrs(span: Span, resp: LLMResponse) -> None:
    span.set_attribute("gen_ai.response.model", resp.model)
    span.set_attribute("gen_ai.usage.input_tokens", resp.usage.input_tokens)
    span.set_attribute("gen_ai.usage.output_tokens", resp.usage.output_tokens)
    span.set_attribute("llm_gateway.cost_usd", resp.cost_usd)
    span.set_attribute("llm_gateway.tool_calling", resp.tool_calling)
