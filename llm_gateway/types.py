"""Anbieterunabhängige Datentypen des Gateways."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel

Message = dict[str, Any]
"""Eine Chat-Nachricht im OpenAI-Format (role, content, tool_calls, tool_call_id)."""

StructuredMode = Literal["json_schema", "json_object", "prompt"]
Network = Literal["cloud", "local"]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]

    def to_openai(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class Attempt:
    """Ein Versuch innerhalb der Fallback-Kette."""

    model_key: str
    provider: str
    outcome: Literal["ok", "error", "skipped"]
    reason: str = ""
    latency_ms: int = 0


@dataclass
class RawResult:
    """Was ein Adapter zurückgibt, bevor das Gateway es aufbereitet."""

    text: str | None
    tool_calls: list[ToolCall]
    usage: Usage
    cost_usd: float | None = None
    model_name: str | None = None  # tatsächlich verwendeter Name (z. B. nach model: auto)
    finish_reason: str | None = None


@dataclass
class LLMResponse:
    text: str | None
    tool_calls: list[ToolCall]
    parsed: BaseModel | None
    usage: Usage
    cost_usd: float
    latency_ms: int
    provider: str
    model: str
    model_key: str
    tool_calling: Literal["native", "emulated", "none"] = "none"
    finish_reason: str | None = None
    attempts: list[Attempt] = field(default_factory=list)

    @property
    def fell_back(self) -> bool:
        return any(a.outcome != "ok" for a in self.attempts)


@dataclass
class EmbeddingResponse:
    vectors: list[list[float]]
    usage: Usage
    cost_usd: float
    provider: str
    model: str
    model_key: str
    attempts: list[Attempt] = field(default_factory=list)
