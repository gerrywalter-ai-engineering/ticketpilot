"""Contract-Tests: derselbe Testsatz gegen jeden echten Anbieter.

    uv run pytest -m contract                       # alle erreichbaren
    uv run pytest -m contract -k lizard             # nur lizard-llm

Ein Anbieter wird übersprungen, wenn sein Key fehlt oder der lokale Server nicht
läuft bzw. das Modell nicht geladen ist. Fähigkeiten, die ein lokales Modell nicht
nativ kann (Tools, JSON-Schema), werden über das Gateway geprüft (Emulation).
Die Ausgabe von `-rs` zeigt, was übersprungen wurde und warum.
"""

from __future__ import annotations

import os

import httpx2
import pytest
from dotenv import load_dotenv
from pydantic import BaseModel

from llm_gateway.config import GatewayConfig, ModelConfig, ProfileConfig, load_config
from llm_gateway.router import Gateway
from llm_gateway.types import ToolSpec

pytestmark = pytest.mark.contract
load_dotenv()

# Lokale Modelle auf CPU können sehr langsam sein (lizard caterpillar: < 1 Token/s).
CONTRACT_TIMEOUT_S = float(os.environ.get("CONTRACT_TIMEOUT_S", "900"))

# Ein Chat-Modell pro Provider, gegen das der Vertrag geprüft wird.
CHAT_MODELS = {
    "openai": "gpt-mini",
    "openrouter": "or-gpt-mini",
    "ollama": "ollama-small",
    "lizard": "lizard-default",
    "lizard_caterpillar": "lizard-caterpillar",
}
EMBED_MODELS = {"openai": "oai-embed-small", "ollama": "ollama-embed"}

WEATHER = ToolSpec(
    name="get_ticket_status",
    description="Liefert den Status eines Support-Tickets anhand seiner ID.",
    parameters={
        "type": "object",
        "properties": {"ticket_id": {"type": "string", "description": "z. B. T-1001"}},
        "required": ["ticket_id"],
    },
)


class Sentiment(BaseModel):
    sentiment: str
    angry: bool


def _available(cfg: GatewayConfig, model_key: str) -> str | None:
    """None wenn nutzbar, sonst Grund fürs Überspringen."""
    m = cfg.models[model_key]
    p = cfg.providers[m.provider]
    key = p.resolved_api_key()
    if p.network == "cloud" and not key:
        return f"{p.api_key_env} nicht gesetzt"
    if p.network == "local":
        try:
            r = httpx2.get(f"{p.resolved_base_url().rstrip('/')}/models", timeout=3)
            r.raise_for_status()
        except httpx2.HTTPError:
            return f"{p.name} nicht erreichbar unter {p.resolved_base_url()}"
        ids = {d.get("id", "") for d in r.json().get("data", [])}
        wanted = m.resolved_model()
        if p.kind == "ollama" and not any(i == wanted or i.startswith(wanted + ":") for i in ids):
            return f"Ollama-Modell '{wanted}' nicht geladen (ollama pull {wanted})"
    return None


def _single_model_gateway(cfg: GatewayConfig, model_key: str) -> Gateway:
    """Gateway mit genau einem Modell pro Rolle, damit kein Fallback das Ergebnis verdeckt."""
    m: ModelConfig = cfg.models[model_key]
    role = "embedding" if m.kind == "embedding" else "chat"
    local = cfg.providers[m.provider].network == "local"
    cfg = cfg.model_copy(deep=True)
    cfg.profiles["contract"] = ProfileConfig(name="contract", offline=local,
                                             roles={role: [model_key]})
    return Gateway(cfg, "contract")


@pytest.fixture(scope="module")
def cfg() -> GatewayConfig:
    return load_config()


@pytest.fixture(params=list(CHAT_MODELS.items()), ids=list(CHAT_MODELS))
def chat_gw(request: pytest.FixtureRequest, cfg: GatewayConfig) -> Gateway:
    _, model_key = request.param
    if reason := _available(cfg, model_key):
        pytest.skip(reason)
    return _single_model_gateway(cfg, model_key)


def test_plain_chat(chat_gw: Gateway) -> None:
    r = chat_gw.chat("chat", [{"role": "user", "content": "Antworte nur mit dem Wort: pong"}],
                     max_tokens=400, timeout_s=CONTRACT_TIMEOUT_S)
    assert r.text and "pong" in r.text.lower()
    assert r.usage.input_tokens > 0, "Provider liefert keine Usage-Felder"


def test_tool_call(chat_gw: Gateway) -> None:
    r = chat_gw.chat(
        "chat",
        [{"role": "user", "content": "Wie ist der Status von Ticket T-1001? Nutze das Tool."}],
        tools=[WEATHER],
        max_tokens=600,
        timeout_s=CONTRACT_TIMEOUT_S,
    )
    assert r.tool_calls, f"kein Tool-Call ({r.tool_calling}), Antwort: {r.text!r}"
    assert r.tool_calls[0].name == "get_ticket_status"
    assert r.tool_calls[0].arguments.get("ticket_id") == "T-1001"
    print(f"\n  tool_calling={r.tool_calling}")


def test_structured_output(chat_gw: Gateway) -> None:
    r = chat_gw.chat(
        "chat",
        [{"role": "user", "content": "Ticket: 'Seit 3 Tagen kann ich mich nicht einloggen!!! "
                                     "Unfassbar!' Bestimme sentiment (positive/neutral/negative) "
                                     "und ob der Kunde wütend ist."}],
        response_schema=Sentiment,
        max_tokens=600,
        timeout_s=CONTRACT_TIMEOUT_S,
    )
    # Vertrag = Protokoll: gültiges, schema-konformes Objekt. Ob der Inhalt stimmt, ist
    # Modellqualität und gehört in die Evals (Phase 4), nicht in den Contract-Test.
    assert isinstance(r.parsed, Sentiment)
    print(f"\n  quality: angry={r.parsed.angry} (erwartet True), sentiment={r.parsed.sentiment!r}")


@pytest.mark.parametrize(("provider", "model_key"), list(EMBED_MODELS.items()),
                         ids=list(EMBED_MODELS))
def test_embeddings(cfg: GatewayConfig, provider: str, model_key: str) -> None:
    if reason := _available(cfg, model_key):
        pytest.skip(reason)
    r = _single_model_gateway(cfg, model_key).embed(["Passwort zurücksetzen", "SSO einrichten"])
    assert len(r.vectors) == 2
    assert len(r.vectors[0]) > 10
    assert len(r.vectors[0]) == len(r.vectors[1])
