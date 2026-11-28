"""Adapter-Schnittstelle."""

from __future__ import annotations

from typing import Any, Protocol

from llm_gateway.config import ModelConfig
from llm_gateway.types import Message, RawResult, ToolSpec, Usage


class Adapter(Protocol):
    name: str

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
    ) -> RawResult: ...

    def embed(
        self, model: ModelConfig, texts: list[str], *, timeout_s: float
    ) -> tuple[list[list[float]], Usage]: ...
