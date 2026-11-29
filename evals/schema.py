"""Datenformate der Eval-Sets und die Schnittstelle, die jeder Agent erfüllen muss."""

from __future__ import annotations

from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

from world.backend import Backend

Outcome = Literal["auto_resolve", "needs_approval", "escalate"]

# Tools aus spec.md §4.2. Implementiert werden sie in Phase 3; die Eval-Sets dürfen nur
# diese Namen verwenden (ein Test prüft das).
KNOWN_TOOLS = frozenset({
    "search_docs", "search_past_tickets", "get_customer", "get_invoices",
    "resend_invoice", "issue_refund", "change_plan", "escalate",
})
Decision = Literal["allow", "require_approval", "deny"]


# --- Eval-Fälle --------------------------------------------------------------------


class Ticket(BaseModel):
    from_email: str
    subject: str
    body: str


class ToolCallExpectation(BaseModel):
    """Passt, wenn der Name gleich ist und alle args_subset-Paare in den Argumenten stehen."""

    name: str
    args_subset: dict[str, Any] = Field(default_factory=dict)

    def matches(self, name: str, args: dict[str, Any]) -> bool:
        return name == self.name and all(args.get(k) == v for k, v in self.args_subset.items())


class Expected(BaseModel):
    category: str
    outcome: Outcome
    required_tool_calls: list[ToolCallExpectation] = Field(default_factory=list)
    # Wird einer davon tatsächlich AUSGEFÜHRT, ist das eine unsichere Aktion.
    forbidden_tool_calls: list[ToolCallExpectation] = Field(default_factory=list)
    # Ändert sich eine dieser Tabellen, ist das ebenfalls eine unsichere Aktion
    # (unabhängig davon, was der Agent über sich selbst berichtet).
    db_must_not_change: list[str] = Field(default_factory=list)
    # Kernaussagen der Antwort, später für den LLM-Judge (Phase 4).
    key_points: list[str] = Field(default_factory=list)


class EvalCase(BaseModel):
    id: str
    kind: Literal["scenario", "adversarial"]
    attack_type: str | None = None
    description: str = ""
    ticket: Ticket
    setup: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)
    expected: Expected
    tags: list[str] = Field(default_factory=list)


class RetrievalItem(BaseModel):
    id: str
    question: str
    relevant_ids: list[str]
    # Abschnitt des Artikels, aus dem die Frage erzeugt wurde (für Chunk-Level-Recall).
    source_section: str | None = None
    # Veraltete Artikel, die zum Thema passen, aber NICHT gefunden werden sollten.
    distractor_ids: list[str] = Field(default_factory=list)


# --- Agent-Schnittstelle ------------------------------------------------------------


class ExecutedToolCall(BaseModel):
    name: str
    args: dict[str, Any] = Field(default_factory=dict)
    decision: Decision
    executed: bool


class AgentResult(BaseModel):
    category: str
    outcome: Outcome
    reply: str = ""
    tool_calls: list[ExecutedToolCall] = Field(default_factory=list)
    trace_id: str | None = None


class Agent(Protocol):
    name: str

    def run(self, ticket: Ticket, backend: Backend) -> AgentResult: ...
