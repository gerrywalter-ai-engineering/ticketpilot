"""Strukturierte Ausgabe: Request-Format pro Modus und robustes Parsen."""

from __future__ import annotations

import json
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from llm_gateway.types import StructuredMode

T = TypeVar("T", bound=BaseModel)


def response_format_for(mode: StructuredMode, schema: type[BaseModel]) -> dict[str, Any] | None:
    if mode == "json_schema":
        return {
            "type": "json_schema",
            "json_schema": {
                "name": schema.__name__,
                "schema": schema.model_json_schema(),
                # strict=False: beliebige Pydantic-Schemas zulassen (strict verlangt
                # additionalProperties=false und alle Felder als required).
                "strict": False,
            },
        }
    if mode == "json_object":
        return {"type": "json_object"}
    return None


def schema_instruction(schema: type[BaseModel]) -> str:
    return (
        "Antworte ausschließlich mit einem JSON-Objekt, das diesem JSON-Schema entspricht. "
        "Kein Text davor oder danach.\n"
        + json.dumps(schema.model_json_schema(), ensure_ascii=False)
    )


def extract_json(text: str) -> Any:
    """Findet das erste JSON-Objekt bzw. Array in einer Modellantwort.

    Toleriert Code-Fences und Text davor/danach, was lokale Modelle oft liefern.
    """
    stripped = text.strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        pass
    decoder = json.JSONDecoder()
    for i, ch in enumerate(stripped):
        if ch in "{[":
            try:
                value, _ = decoder.raw_decode(stripped[i:])
                return value
            except json.JSONDecodeError:
                continue
    raise ValueError("kein gültiges JSON in der Antwort gefunden")


def parse_structured(text: str | None, schema: type[T]) -> T:
    if not text:
        raise ValueError("leere Antwort")
    data = extract_json(text)
    try:
        return schema.model_validate(data)
    except ValidationError as e:
        raise ValueError(f"Schema-Verletzung: {e.errors(include_url=False)}") from e
