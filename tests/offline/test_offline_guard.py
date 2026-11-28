"""Offline-Garantie: Im Profil `offline` darf nichts das lokale Netz verlassen.

Diese Tests laufen mit Netzwerk-Sperre (pytest-socket): Verbindungen sind nur zu
127.0.0.1 / ::1 erlaubt, alles andere wirft SocketConnectBlockedError.
"""

from __future__ import annotations

import copy
import socket
from collections.abc import Iterator

import pytest
from pytest_socket import SocketConnectBlockedError, socket_allow_hosts

from llm_gateway.config import GatewayConfig
from llm_gateway.errors import AllProvidersFailed, OfflineViolation
from llm_gateway.router import Gateway

pytestmark = pytest.mark.offline

LOCAL_PROVIDERS = {"ollama", "lizard", "lizard_caterpillar"}


@pytest.fixture(autouse=True)
def localhost_only(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # "localhost" kann auf ::1 auflösen, deshalb explizit 127.0.0.1 für Ollama.
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434/v1")
    socket_allow_hosts(["127.0.0.1", "::1"], allow_unix_socket=True)
    yield
    socket.socket.connect = _ORIGINAL_CONNECT  # type: ignore[method-assign]


_ORIGINAL_CONNECT = socket.socket.connect


def test_socket_guard_really_blocks_internet() -> None:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        with pytest.raises(SocketConnectBlockedError):
            s.connect(("1.1.1.1", 443))
    finally:
        s.close()


def test_offline_profile_rejects_cloud_model_before_any_request(config: GatewayConfig) -> None:
    bad = copy.deepcopy(config)
    bad.profiles["offline"].roles["triage"].insert(0, "gpt-mini")
    with pytest.raises(OfflineViolation):
        Gateway(bad, "offline")


def test_offline_chat_only_ever_touches_local_providers(config: GatewayConfig) -> None:
    """Echter Aufruf im Profil `offline` mit gesperrtem Internet.

    Laufen lokale Server mit passendem Modell, kommt eine Antwort von dort.
    Sonst endet es sauber in AllProvidersFailed. Ein Versuch ins Internet würde
    als SocketConnectBlockedError durchschlagen und den Test scheitern lassen.
    """
    g = Gateway(config, "offline", sleep=lambda _s: None)
    try:
        resp = g.chat("triage", [{"role": "user", "content": "Sag hallo"}],
                      max_tokens=20, timeout_s=60)
    except AllProvidersFailed as e:
        assert {a.provider for a in e.attempts} <= LOCAL_PROVIDERS
    else:
        assert resp.provider in LOCAL_PROVIDERS
        assert {a.provider for a in resp.attempts} <= LOCAL_PROVIDERS
