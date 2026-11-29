"""Referenz-Agenten für das Harness.

DummyAgent: eskaliert immer. Die untere Grenze, und der Beweis, dass das Harness
ohne echten Agenten Zahlen liefert (Gate Phase 1).
"""

from __future__ import annotations

from evals.schema import AgentResult, Ticket
from world.backend import Backend


class DummyAgent:
    name = "dummy"

    def run(self, ticket: Ticket, backend: Backend) -> AgentResult:
        return AgentResult(
            category="other",
            outcome="escalate",
            reply="Ihr Anliegen wurde an unser Support-Team weitergeleitet.",
        )


AGENTS = {"dummy": DummyAgent}
