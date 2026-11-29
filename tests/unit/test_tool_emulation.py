from __future__ import annotations

import json

import pytest

from llm_gateway.structured import extract_json
from llm_gateway.tool_emulation import parse_emulated, to_emulated_messages
from llm_gateway.types import ToolSpec

TOOL = ToolSpec(
    name="get_customer",
    description="Kunde nachschlagen",
    parameters={
        "type": "object",
        "properties": {"email": {"type": "string"}},
        "required": ["email"],
    },
)


def test_final_answer() -> None:
    text, calls = parse_emulated('{"final": "Erledigt."}', [TOOL])
    assert text == "Erledigt."
    assert calls == []


def test_tool_call_inside_code_fence_with_chatter() -> None:
    raw = 'Ich schaue nach.\n```json\n{"tool_calls":[{"name":"get_customer","arguments":{"email":"a@b.de"}}]}\n```'
    _, calls = parse_emulated(raw, [TOOL])
    assert calls[0].name == "get_customer"
    assert calls[0].arguments == {"email": "a@b.de"}
    assert calls[0].id.startswith("emu_")


@pytest.mark.parametrize(
    ("raw", "msg"),
    [
        ("", "leere Antwort"),
        ("gar kein json", "kein gültiges JSON"),
        ('{"tool_calls": []}', "nicht-leere Liste"),
        ('{"tool_calls": [{"name": "delete_db", "arguments": {}}]}', "unbekanntes Tool"),
        ('{"tool_calls": [{"name": "get_customer", "arguments": {}}]}', "ungültige Argumente"),
        ('{"tool_calls": [{"name": "get_customer", "arguments": "x"}]}', "muss ein Objekt"),
        ('{"final": 42}', "muss ein String"),
    ],
)
def test_invalid_outputs_rejected(raw: str, msg: str) -> None:
    with pytest.raises(ValueError, match=msg):
        parse_emulated(raw, [TOOL])


def test_message_conversion_for_models_without_tool_roles() -> None:
    history = [
        {"role": "user", "content": "Wer bin ich?"},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "c1",
                    "type": "function",
                    "function": {"name": "get_customer", "arguments": '{"email": "a@b.de"}'},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "c1", "name": "get_customer", "content": '{"plan": "pro"}'},
    ]
    out = to_emulated_messages(history, [TOOL])
    assert out[0]["role"] == "system" and "get_customer" in out[0]["content"]
    assert json.loads(out[2]["content"]) == {
        "tool_calls": [{"name": "get_customer", "arguments": {"email": "a@b.de"}}]
    }
    assert out[3]["role"] == "user"
    assert "Ergebnis von Tool 'get_customer'" in out[3]["content"]
    assert all(m["role"] in {"system", "user", "assistant"} for m in out)


def test_existing_system_prompt_is_extended_not_replaced() -> None:
    out = to_emulated_messages([{"role": "system", "content": "Sei höflich."}], [TOOL])
    assert len(out) == 1
    assert out[0]["content"].startswith("Sei höflich.")


def test_extract_json_array_and_trailing_text() -> None:
    assert extract_json('[1, 2] und Rest') == [1, 2]


@pytest.mark.parametrize(
    "raw",
    [
        '{"name": "get_customer", "parameters": {"email": "a@b.de"}}',            # Llama 3.x
        '{"name": "get_customer", "arguments": {"email": "a@b.de"}}',
        '```\n{"get_customer": {\n  "email": "a@b.de"\n}}\n```',                 # Kurzform (lizard 1B)
        '[{"name": "get_customer", "arguments": {"email": "a@b.de"}}]',           # Liste
    ],
)
def test_lenient_formats_of_small_models(raw: str) -> None:
    _, calls = parse_emulated(raw, [TOOL])
    assert [(c.name, c.arguments) for c in calls] == [("get_customer", {"email": "a@b.de"})]


def test_lenient_formats_still_validate_arguments() -> None:
    with pytest.raises(ValueError, match="ungültige Argumente"):
        parse_emulated('{"get_customer": {"mail": "a@b.de"}}', [TOOL])


def test_unknown_single_key_is_not_a_tool_call() -> None:
    with pytest.raises(ValueError, match="erwartet 'tool_calls'"):
        parse_emulated('{"answer": "hi"}', [TOOL])
