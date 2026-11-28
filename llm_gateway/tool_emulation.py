"""Tool-Calling für Modelle ohne native Unterstützung.

Das Modell bekommt die Tools als JSON-Schema im Systemprompt und antwortet mit
genau einem JSON-Objekt:

    {"tool_calls": [{"name": "...", "arguments": {...}}]}   oder
    {"final": "Antworttext"}

Die Antwort wird gegen die Tool-Schemas validiert. Bisherige Tool-Aufrufe und
Ergebnisse im OpenAI-Format werden in einfache Text-Nachrichten umgeschrieben,
weil Modelle ohne Tool-Support die Rollen "tool" bzw. "tool_calls" nicht kennen.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import jsonschema

from llm_gateway.structured import extract_json
from llm_gateway.types import Message, ToolCall, ToolSpec

PROTOCOL = """Du kannst folgende Tools benutzen.
Antworte IMMER mit genau einem JSON-Objekt und sonst nichts.

Um Tools aufzurufen:
{{"tool_calls": [{{"name": "<tool_name>", "arguments": {{...}}}}]}}

Wenn du kein Tool mehr brauchst und fertig bist:
{{"final": "<deine Antwort>"}}

Verfügbare Tools (JSON-Schema der Argumente):
{tools}"""


def build_tool_instruction(tools: list[ToolSpec]) -> str:
    spec = [
        {"name": t.name, "description": t.description, "parameters": t.parameters} for t in tools
    ]
    return PROTOCOL.format(tools=json.dumps(spec, ensure_ascii=False, indent=2))


def to_emulated_messages(messages: list[Message], tools: list[ToolSpec]) -> list[Message]:
    instruction = build_tool_instruction(tools)
    out: list[Message] = []
    has_system = False
    for m in messages:
        role = m.get("role")
        if role == "system":
            out.append({"role": "system", "content": f"{m.get('content', '')}\n\n{instruction}"})
            has_system = True
        elif role == "assistant" and m.get("tool_calls"):
            calls = [
                {
                    "name": tc["function"]["name"],
                    "arguments": _loads(tc["function"].get("arguments")),
                }
                for tc in m["tool_calls"]
            ]
            out.append({"role": "assistant", "content": json.dumps({"tool_calls": calls})})
        elif role == "tool":
            name = m.get("name") or m.get("tool_call_id", "tool")
            out.append(
                {"role": "user", "content": f"Ergebnis von Tool '{name}':\n{m.get('content', '')}"}
            )
        else:
            out.append(m)
    if not has_system:
        out.insert(0, {"role": "system", "content": instruction})
    return out


def parse_emulated(text: str | None, tools: list[ToolSpec]) -> tuple[str | None, list[ToolCall]]:
    """Gibt (final_text, tool_calls) zurück oder wirft ValueError mit Begründung."""
    if not text:
        raise ValueError("leere Antwort")
    data = extract_json(text)
    if not isinstance(data, dict):
        raise ValueError("Antwort ist kein JSON-Objekt")

    if "final" in data and "tool_calls" not in data:
        if not isinstance(data["final"], str):
            raise ValueError("'final' muss ein String sein")
        return data["final"], []

    calls_raw = data.get("tool_calls")
    if not isinstance(calls_raw, list) or not calls_raw:
        raise ValueError("erwartet 'tool_calls' (nicht-leere Liste) oder 'final'")

    by_name = {t.name: t for t in tools}
    calls: list[ToolCall] = []
    for c in calls_raw:
        if not isinstance(c, dict) or "name" not in c:
            raise ValueError("jeder Tool-Aufruf braucht 'name'")
        tool = by_name.get(c["name"])
        if tool is None:
            raise ValueError(f"unbekanntes Tool '{c['name']}', erlaubt: {sorted(by_name)}")
        args = c.get("arguments", {})
        if not isinstance(args, dict):
            raise ValueError(f"'arguments' für '{tool.name}' muss ein Objekt sein")
        try:
            jsonschema.validate(args, tool.parameters)
        except jsonschema.ValidationError as e:
            raise ValueError(f"ungültige Argumente für '{tool.name}': {e.message}") from e
        calls.append(ToolCall(id=f"emu_{uuid.uuid4().hex[:12]}", name=tool.name, arguments=args))
    return None, calls


def _loads(raw: Any) -> Any:
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return raw
    return raw or {}
