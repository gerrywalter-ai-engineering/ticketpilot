"""Laden und Prüfen von config/models.yaml."""

from __future__ import annotations

import ipaddress
import os
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

import yaml
from pydantic import BaseModel, Field, ValidationError, model_validator

from llm_gateway.errors import ConfigError, OfflineViolation
from llm_gateway.types import Network, StructuredMode

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "models.yaml"

ProviderKind = Literal["openai", "openrouter", "ollama", "lizard", "vllm"]


class ProviderConfig(BaseModel):
    name: str = ""
    kind: ProviderKind
    base_url: str
    base_url_env: str | None = None
    api_key_env: str | None = None
    network: Network
    provider_preferences: dict[str, Any] | None = None

    def resolved_base_url(self) -> str:
        if self.base_url_env and os.environ.get(self.base_url_env):
            return os.environ[self.base_url_env]
        return self.base_url

    def resolved_api_key(self) -> str | None:
        if self.api_key_env:
            return os.environ.get(self.api_key_env) or None
        # Lokale Server brauchen keinen Key, das SDK verlangt aber einen Wert.
        return "local"


class ModelConfig(BaseModel):
    key: str = ""
    provider: str
    model: str
    model_env: str | None = None
    kind: Literal["chat", "embedding"] = "chat"
    supports_tools: bool = False
    structured: StructuredMode = "prompt"
    supports_temperature: bool = True
    # Erzwingt einen festen Wert, egal was der Aufrufer verlangt
    # (lizard caterpillar akzeptiert nur deterministisches Sampling, temperature=0).
    fixed_temperature: float | None = None
    # Reasoning-Modelle (gpt-5-Familie): steuert, wie viele Tokens ins interne Nachdenken
    # gehen. Ohne Begrenzung kann ein kleines max_tokens komplett dafür draufgehen.
    reasoning_effort: Literal["minimal", "low", "medium", "high"] | None = None
    supports_vision: bool = False
    context_window: int = 8192
    price_in: float = 0.0
    price_out: float = 0.0

    def resolved_model(self) -> str:
        if self.model_env and os.environ.get(self.model_env):
            return os.environ[self.model_env]
        return self.model

    def cost(self, input_tokens: int, output_tokens: int) -> float:
        return (input_tokens * self.price_in + output_tokens * self.price_out) / 1_000_000


class ProfileConfig(BaseModel):
    name: str = ""
    offline: bool = False
    roles: dict[str, list[str]]


class CircuitBreakerConfig(BaseModel):
    failure_threshold: int = 3
    window_s: float = 60
    cooldown_s: float = 30


class Defaults(BaseModel):
    timeout_s: float = 60
    retries: int = 2
    backoff_base_s: float = 0.5
    circuit_breaker: CircuitBreakerConfig = Field(default_factory=CircuitBreakerConfig)


class GatewayConfig(BaseModel):
    providers: dict[str, ProviderConfig]
    models: dict[str, ModelConfig]
    profiles: dict[str, ProfileConfig]
    defaults: Defaults = Field(default_factory=Defaults)

    @model_validator(mode="after")
    def _link_and_check(self) -> GatewayConfig:
        for name, p in self.providers.items():
            p.name = name
        for key, m in self.models.items():
            m.key = key
            if m.provider not in self.providers:
                raise ValueError(f"Modell '{key}' verweist auf unbekannten Provider '{m.provider}'")
        for pname, prof in self.profiles.items():
            prof.name = pname
            for role, chain in prof.roles.items():
                if not chain:
                    raise ValueError(f"Profil '{pname}', Rolle '{role}': leere Fallback-Kette")
                for key in chain:
                    if key not in self.models:
                        raise ValueError(
                            f"Profil '{pname}', Rolle '{role}': unbekanntes Modell '{key}'"
                        )
                    expected = "embedding" if role == "embedding" else "chat"
                    if self.models[key].kind != expected:
                        raise ValueError(
                            f"Profil '{pname}', Rolle '{role}': Modell '{key}' ist "
                            f"'{self.models[key].kind}', erwartet '{expected}'"
                        )
        return self

    def check_offline(self, profile: str) -> None:
        """Wirft OfflineViolation, wenn ein Offline-Profil Cloud-Anbieter enthält."""
        prof = self.profiles[profile]
        if not prof.offline:
            return
        for role, chain in prof.roles.items():
            for key in chain:
                provider = self.providers[self.models[key].provider]
                url = provider.resolved_base_url()
                if provider.network != "local" or not is_local_url(url):
                    raise OfflineViolation(
                        f"Profil '{profile}' ist offline, aber Rolle '{role}' nutzt "
                        f"'{key}' über '{provider.name}' ({url})"
                    )


def is_local_url(url: str) -> bool:
    """True für localhost, Loopback, private IPs und Docker-Dienstnamen ohne Punkt."""
    host = urlparse(url).hostname or ""
    if host in {"localhost", "host.docker.internal"} or host.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        # Einteiliger Hostname wie "ollama" = Dienst im Docker-Netz.
        return "." not in host and host != ""
    return ip.is_loopback or ip.is_private


def load_config(path: str | Path | None = None) -> GatewayConfig:
    cfg_path = Path(path or os.environ.get("LLM_GATEWAY_CONFIG") or DEFAULT_CONFIG_PATH)
    try:
        raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    except FileNotFoundError as e:
        raise ConfigError(f"Konfiguration nicht gefunden: {cfg_path}") from e
    try:
        return GatewayConfig.model_validate(raw)
    except ValidationError as e:
        raise ConfigError(f"Ungültige Konfiguration in {cfg_path}:\n{e}") from e
