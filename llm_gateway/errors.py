"""Fehlerklassen des Gateways."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from llm_gateway.types import Attempt


class GatewayError(Exception):
    """Basisklasse."""


class ConfigError(GatewayError):
    """Ungültige oder unvollständige Konfiguration."""


class OfflineViolation(GatewayError):
    """Ein Profil mit offline=true würde einen Cloud-Anbieter ansprechen."""


class ProviderError(GatewayError):
    """Ein Anbieter-Aufruf ist fehlgeschlagen.

    retryable=True: dasselbe Modell erneut versuchen (Timeout, 429, 5xx, Verbindung).
    retryable=False: sofort zum nächsten Modell der Kette (401, 400, fehlender Key).
    """

    def __init__(self, provider: str, reason: str, *, retryable: bool, status: int | None = None):
        super().__init__(f"{provider}: {reason}")
        self.provider = provider
        self.reason = reason
        self.retryable = retryable
        self.status = status


class StructuredOutputError(GatewayError):
    """Antwort passt auch nach Reparatur-Versuch nicht zum Schema."""


class AllProvidersFailed(GatewayError):
    def __init__(self, role: str, attempts: list[Attempt]):
        summary = "; ".join(f"{a.model_key}={a.outcome}({a.reason})" for a in attempts)
        super().__init__(f"Alle Modelle für Rolle '{role}' fehlgeschlagen: {summary}")
        self.role = role
        self.attempts = attempts
