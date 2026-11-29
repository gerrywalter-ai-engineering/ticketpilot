from __future__ import annotations

import copy

import pytest

from llm_gateway.config import GatewayConfig, is_local_url, load_config
from llm_gateway.errors import ConfigError, OfflineViolation
from llm_gateway.router import Gateway


def test_shipped_config_loads_and_all_profiles_start(config: GatewayConfig) -> None:
    assert {"cloud", "offline", "hybrid"} <= set(config.profiles)
    for name in config.profiles:
        Gateway(config, name)


def test_online_profiles_use_only_openai_models(config: GatewayConfig) -> None:
    """Vorgabe: online nur OpenAI, direkt oder über OpenRouter (openai/...)."""
    for pname in ("cloud", "hybrid"):
        for chain in config.profiles[pname].roles.values():
            for key in chain:
                m = config.models[key]
                provider = config.providers[m.provider]
                if provider.network == "cloud":
                    assert provider.kind in {"openai", "openrouter"}
                    if provider.kind == "openrouter":
                        assert m.model.startswith("openai/"), key


def test_openrouter_restricted_to_openai_without_data_collection(config: GatewayConfig) -> None:
    prefs = config.providers["openrouter"].provider_preferences or {}
    assert prefs.get("only") == ["openai"]
    assert prefs.get("data_collection") == "deny"


def test_offline_profile_contains_only_local_providers(config: GatewayConfig) -> None:
    config.check_offline("offline")
    for chain in config.profiles["offline"].roles.values():
        for key in chain:
            assert config.providers[config.models[key].provider].network == "local"


def test_both_lizard_engines_configured(config: GatewayConfig) -> None:
    assert config.providers["lizard"].base_url.endswith(":8013/v1")
    assert config.providers["lizard_caterpillar"].base_url.endswith(":8014/v1")


def test_offline_violation_when_cloud_model_in_offline_profile(config: GatewayConfig) -> None:
    bad = copy.deepcopy(config)
    bad.profiles["offline"].roles["agent"].append("gpt-large")
    with pytest.raises(OfflineViolation):
        Gateway(bad, "offline")


def test_offline_violation_when_local_provider_points_to_internet(
    config: GatewayConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OLLAMA_BASE_URL", "https://ollama.example.com/v1")
    with pytest.raises(OfflineViolation):
        Gateway(config, "offline")


def test_env_overrides_url_and_model(config: GatewayConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIZARD_BASE_URL", "http://127.0.0.1:9999/v1")
    monkeypatch.setenv("LIZARD_MODEL", "my-gguf")
    assert config.providers["lizard"].resolved_base_url() == "http://127.0.0.1:9999/v1"
    assert config.models["lizard-default"].resolved_model() == "my-gguf"


def test_unknown_model_reference_rejected(config: GatewayConfig) -> None:
    raw = config.model_dump()
    raw["profiles"]["cloud"]["roles"]["agent"] = ["does-not-exist"]
    with pytest.raises(ValueError, match="unbekanntes Modell"):
        GatewayConfig.model_validate(raw)


def test_embedding_role_requires_embedding_model(config: GatewayConfig) -> None:
    raw = config.model_dump()
    raw["profiles"]["cloud"]["roles"]["embedding"] = ["gpt-mini"]
    with pytest.raises(ValueError, match="erwartet 'embedding'"):
        GatewayConfig.model_validate(raw)


def test_unknown_profile(config: GatewayConfig) -> None:
    with pytest.raises(ConfigError):
        Gateway(config, "nope")


def test_missing_config_file() -> None:
    with pytest.raises(ConfigError):
        load_config("does/not/exist.yaml")


@pytest.mark.parametrize(
    ("url", "local"),
    [
        ("http://127.0.0.1:11434/v1", True),
        ("http://localhost:8013/v1", True),
        ("http://ollama:11434/v1", True),
        ("http://192.168.1.20:8013/v1", True),
        ("http://host.docker.internal:8013/v1", True),
        ("https://api.openai.com/v1", False),
        ("https://openrouter.ai/api/v1", False),
        ("http://8.8.8.8/v1", False),
    ],
)
def test_is_local_url(url: str, local: bool) -> None:
    assert is_local_url(url) is local


def test_kaggle_profile_is_local_vllm_only(config: GatewayConfig) -> None:
    config.check_offline("kaggle")
    prof = config.profiles["kaggle"]
    assert prof.offline
    for chain in prof.roles.values():
        assert [config.models[k].provider for k in chain] == ["vllm"]
    assert config.models["vllm-qwen14b"].structured == "json_object"  # siehe models.yaml
