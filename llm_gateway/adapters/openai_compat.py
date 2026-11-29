"""Ein Adapter für alle OpenAI-kompatiblen Anbieter.

OpenAI, OpenRouter, Ollama (/v1) und beide lizard-llm-Engines sprechen dasselbe
Protokoll. Die Unterschiede (Header, Parameter-Namen, Kostenfelder) stecken in
den kleinen Unterklassen am Ende der Datei.
"""

from __future__ import annotations

import json
from typing import Any

import httpx2
import openai
from openai import OpenAI

from llm_gateway.config import ModelConfig, ProviderConfig
from llm_gateway.errors import ProviderError
from llm_gateway.types import Message, RawResult, ToolCall, ToolSpec, Usage


class OpenAICompatAdapter:
    def __init__(
        self,
        provider: ProviderConfig,
        client: OpenAI | None = None,
        *,
        http_client: httpx2.Client | None = None,
    ):
        self.provider = provider
        self.name = provider.name
        self._client = client
        self._http_client = http_client
        self._auto_model: str | None = None

    # --- Client ---------------------------------------------------------------

    def model_name(self, model: ModelConfig) -> str:
        """Konkreter Modellname. `auto` = erstes Modell aus GET /models (z. B. lizard-llm,
        das immer genau ein geladenes Modell bedient). Wird pro Adapter gecacht."""
        name = model.resolved_model()
        if name != "auto":
            return name
        if self._auto_model is None:
            listing = self._call(lambda: self._get_client().models.list())
            ids = [m.id for m in listing.data]
            if not ids:
                raise ProviderError(self.name, "no_model_loaded", retryable=False)
            self._auto_model = ids[0]
        return self._auto_model

    def _get_client(self) -> OpenAI:
        if self._client is None:
            api_key = self.provider.resolved_api_key()
            if not api_key:
                raise ProviderError(
                    self.name,
                    f"missing_api_key ({self.provider.api_key_env} nicht gesetzt)",
                    retryable=False,
                )
            # Retries macht das Gateway selbst, damit Fallback und Tracing stimmen.
            self._client = OpenAI(
                api_key=api_key,
                base_url=self.provider.resolved_base_url(),
                max_retries=0,
                http_client=self._http_client,
            )
        return self._client

    # --- Anbieter-spezifische Haken --------------------------------------------

    def _extra_headers(self) -> dict[str, str] | None:
        return None

    def _extra_body(self) -> dict[str, Any] | None:
        return None

    def _max_tokens_param(self) -> str:
        return "max_tokens"

    def _extract_cost(self, usage: Any) -> float | None:
        return None

    def _reasoning_kwargs(self, effort: str) -> dict[str, Any]:
        return {"reasoning_effort": effort}

    # --- Aufrufe ------------------------------------------------------------------

    def chat(
        self,
        model: ModelConfig,
        messages: list[Message],
        *,
        tools: list[ToolSpec] | None,
        response_format: dict[str, Any] | None,
        temperature: float | None,
        max_tokens: int | None,
        timeout_s: float,
    ) -> RawResult:
        kwargs: dict[str, Any] = {
            "model": self.model_name(model),
            "messages": messages,
            "timeout": timeout_s,
        }
        if tools:
            kwargs["tools"] = [t.to_openai() for t in tools]
        if response_format:
            kwargs["response_format"] = response_format
        if model.fixed_temperature is not None:
            kwargs["temperature"] = model.fixed_temperature
        elif temperature is not None and model.supports_temperature:
            kwargs["temperature"] = temperature
        if max_tokens is not None:
            kwargs[self._max_tokens_param()] = max_tokens
        if headers := self._extra_headers():
            kwargs["extra_headers"] = headers
        if body := self._extra_body():
            kwargs["extra_body"] = body
        # Nach extra_body, damit OpenRouter sein Reasoning-Objekt dort ergänzen kann.
        if model.reasoning_effort:
            kwargs.update(self._reasoning_kwargs(model.reasoning_effort))

        resp = self._call(lambda: self._get_client().chat.completions.create(**kwargs))

        if not resp.choices:
            raise ProviderError(self.name, "empty_choices", retryable=True)
        msg = resp.choices[0].message
        tool_calls = [
            ToolCall(id=tc.id, name=tc.function.name, arguments=_parse_args(tc.function.arguments))
            for tc in (msg.tool_calls or [])
            if tc.type == "function"
        ]
        usage = Usage(
            input_tokens=getattr(resp.usage, "prompt_tokens", 0) or 0,
            output_tokens=getattr(resp.usage, "completion_tokens", 0) or 0,
        )
        return RawResult(
            text=msg.content,
            tool_calls=tool_calls,
            usage=usage,
            cost_usd=self._extract_cost(resp.usage),
            model_name=kwargs["model"],
            finish_reason=resp.choices[0].finish_reason,
        )

    def embed(
        self, model: ModelConfig, texts: list[str], *, timeout_s: float
    ) -> tuple[list[list[float]], Usage]:
        resp = self._call(
            lambda: self._get_client().embeddings.create(
                model=self.model_name(model), input=texts, timeout=timeout_s
            )
        )
        vectors = [d.embedding for d in sorted(resp.data, key=lambda d: d.index)]
        usage = Usage(input_tokens=getattr(resp.usage, "prompt_tokens", 0) or 0)
        return vectors, usage

    def _call(self, fn: Any) -> Any:
        """Übersetzt SDK-Fehler in ProviderError mit retryable-Flag."""
        try:
            return fn()
        except openai.APITimeoutError as e:
            raise ProviderError(self.name, "timeout", retryable=True) from e
        except openai.APIConnectionError as e:
            raise ProviderError(self.name, f"connection_error: {e}", retryable=True) from e
        except openai.RateLimitError as e:
            raise ProviderError(self.name, "rate_limited", retryable=True, status=429) from e
        except openai.InternalServerError as e:
            raise ProviderError(
                self.name, f"server_error_{e.status_code}", retryable=True, status=e.status_code
            ) from e
        except openai.APIStatusError as e:
            raise ProviderError(
                self.name,
                f"http_{e.status_code}: {_short(e.message)}",
                retryable=False,
                status=e.status_code,
            ) from e


class OpenAIAdapter(OpenAICompatAdapter):
    def _max_tokens_param(self) -> str:
        # Neuere OpenAI-Modelle akzeptieren nur max_completion_tokens.
        return "max_completion_tokens"


class OpenRouterAdapter(OpenAICompatAdapter):
    def _extra_headers(self) -> dict[str, str]:
        return {"X-Title": "TicketPilot"}

    def _extra_body(self) -> dict[str, Any]:
        body: dict[str, Any] = {"usage": {"include": True}}
        if self.provider.provider_preferences:
            body["provider"] = self.provider.provider_preferences
        return body

    def _reasoning_kwargs(self, effort: str) -> dict[str, Any]:
        # OpenRouter normalisiert Reasoning über ein eigenes Objekt im Body.
        return {"extra_body": {**self._extra_body(), "reasoning": {"effort": effort}}}

    def _extract_cost(self, usage: Any) -> float | None:
        extra = getattr(usage, "model_extra", None) or {}
        cost = extra.get("cost")
        return float(cost) if cost is not None else None


class OllamaAdapter(OpenAICompatAdapter):
    pass


class LizardAdapter(OpenAICompatAdapter):
    """lizard-llm (native auf :8013, caterpillar auf :8014), OpenAI-kompatibel."""


class VllmAdapter(OpenAICompatAdapter):
    """vLLM-Server (z. B. im Kaggle-Notebook auf 2x T4), OpenAI-kompatibel.

    vLLM erzwingt response_format=json_schema per Guided Decoding: die Ausgabe ist
    garantiert schema-konform, Reparatur-Retries fallen praktisch weg.
    """


ADAPTER_CLASSES: dict[str, type[OpenAICompatAdapter]] = {
    "openai": OpenAIAdapter,
    "openrouter": OpenRouterAdapter,
    "ollama": OllamaAdapter,
    "lizard": LizardAdapter,
    "vllm": VllmAdapter,
}


def build_adapter(
    provider: ProviderConfig, *, http_client: httpx2.Client | None = None
) -> OpenAICompatAdapter:
    return ADAPTER_CLASSES[provider.kind](provider, http_client=http_client)


def _parse_args(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return {"_raw": raw}
    return value if isinstance(value, dict) else {"_value": value}


def _short(text: str, limit: int = 200) -> str:
    return text if len(text) <= limit else text[:limit] + "…"
