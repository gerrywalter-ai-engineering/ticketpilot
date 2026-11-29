"""Gemeinsame Bausteine der Daten-Generatoren (Phase 1).

Grundsatz: Code entscheidet, WAS erzeugt wird (deterministischer Plan mit Seed),
das LLM nur, WIE es formuliert ist. Jede Ausgabe läuft durch ein Pydantic-Schema
und eine Validierung; Herkunft (Modell, Prompt-Hash, Datum) wird mitgeschrieben.
"""

from __future__ import annotations

import hashlib
import re
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, TypeVar

from pydantic import BaseModel

from llm_gateway import Gateway, LLMResponse

T = TypeVar("T", bound=BaseModel)


def wrap_list(data: Any, key: str, item_marker: str) -> Any:
    """Toleriert die Formate kleiner lokaler Modelle für eine Liste unter `key`.

    Akzeptiert `[...]` (nackte Liste) und `{item_marker: ...}` (ein einzelnes Element)
    und macht daraus `{key: [...]}`. Alles andere bleibt unverändert und wird danach
    normal (streng) validiert.
    """
    if isinstance(data, list):
        return {key: data}
    if isinstance(data, dict) and key not in data and item_marker in data:
        return {key: [data]}
    return data


def prompt_hash(*parts: str) -> str:
    return hashlib.sha256("\n\x1e\n".join(parts).encode()).hexdigest()[:12]


def normalize(text: str) -> str:
    """Für Duplikat-Erkennung: Kleinschreibung, nur Buchstaben/Ziffern, einfache Leerzeichen."""
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text.lower())).strip()


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class CostMeter:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    fallbacks: int = 0
    models: set[str] = field(default_factory=set)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def add(self, resp: LLMResponse) -> None:
        with self._lock:
            self.calls += 1
            self.input_tokens += resp.usage.input_tokens
            self.output_tokens += resp.usage.output_tokens
            self.cost_usd += resp.cost_usd
            self.fallbacks += int(resp.fell_back)
            self.models.add(f"{resp.provider}:{resp.model}")

    def summary(self) -> dict[str, Any]:
        return {
            "calls": self.calls,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cost_usd": round(self.cost_usd, 4),
            "fallbacks": self.fallbacks,
            "models": sorted(self.models),
        }


def generate_structured(gw: Gateway, meter: CostMeter, *, system: str, user: str,
                        schema: type[T], max_tokens: int = 4000,
                        timeout_s: float = 180) -> T:
    resp = gw.chat(
        "generate",
        [{"role": "system", "content": system}, {"role": "user", "content": user}],
        response_schema=schema,
        max_tokens=max_tokens,
        timeout_s=timeout_s,
    )
    meter.add(resp)
    if resp.parsed is None:  # vom Gateway eigentlich ausgeschlossen
        raise ValueError(f"keine strukturierte Antwort (finish_reason={resp.finish_reason})")
    assert isinstance(resp.parsed, schema)
    return resp.parsed
