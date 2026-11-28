from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import pytest

from llm_gateway.config import GatewayConfig, ModelConfig, load_config
from llm_gateway.types import Message, RawResult, ToolSpec, Usage

Step = RawResult | Exception | Callable[..., RawResult]


@dataclass
class FakeAdapter:
    """Spielt eine Liste vorbereiteter Antworten oder Fehler ab und merkt sich die Aufrufe."""

    name: str
    script: list[Step] = field(default_factory=list)
    calls: list[dict[str, Any]] = field(default_factory=list)
    vectors: list[list[float]] | Exception | None = None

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
        self.calls.append(
            {
                "model": model.key,
                "messages": messages,
                "tools": tools,
                "response_format": response_format,
                "temperature": temperature,
            }
        )
        if not self.script:
            raise AssertionError(f"{self.name}: unerwarteter Aufruf")
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        if callable(step):
            return step(messages=messages, tools=tools)
        return step

    def embed(
        self, model: ModelConfig, texts: list[str], *, timeout_s: float
    ) -> tuple[list[list[float]], Usage]:
        self.calls.append({"model": model.key, "texts": texts})
        if isinstance(self.vectors, Exception):
            raise self.vectors
        return self.vectors or [[0.0, 1.0] for _ in texts], Usage(input_tokens=len(texts))


def ok(text: str = "ok", tokens: tuple[int, int] = (10, 5), **kw: Any) -> RawResult:
    return RawResult(text=text, tool_calls=kw.get("tool_calls", []), usage=Usage(*tokens),
                     cost_usd=kw.get("cost_usd"))


@pytest.fixture
def config() -> GatewayConfig:
    return load_config()


@pytest.fixture
def fakes(config: GatewayConfig) -> dict[str, FakeAdapter]:
    return {name: FakeAdapter(name) for name in config.providers}


@pytest.fixture
def no_sleep() -> Callable[[float], None]:
    return lambda _s: None
