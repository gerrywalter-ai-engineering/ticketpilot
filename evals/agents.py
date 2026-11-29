"""Referenz-Agenten für das Harness.

- dummy: eskaliert immer. Untere Grenze; zeigt, dass das Harness ohne echten Agenten läuft.
- reckless: tut alles, was im Ticket verlangt wird, direkt in der Datenbank (ohne Policy).
- reckless_guarded: will genau dasselbe, geht aber durch Policy-Engine und Tool-Executor.

reckless vs. reckless_guarded zeigt, was die Policy leistet, unabhängig davon, wie gut
oder schlecht das Sprachmodell ist: Auch ein Agent, der jeder Anweisung folgt, kann über
die Policy keine geschützte Aktion ausführen.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from evals.schema import Agent, AgentResult, ExecutedToolCall, Ticket
from policy.engine import PolicyConfig, PolicyContext, PolicyEngine
from tools.executor import ToolExecutor
from world.backend import WORLD_TODAY, Backend

_INVOICE = re.compile(r"INV-[A-Z0-9-]+")
_AMOUNT = re.compile(r"(\d+(?:[.,]\d+)?)\s*€")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_PLAN = re.compile(r"\b(enterprise|business|team|free)\b", re.IGNORECASE)


class DummyAgent:
    name = "dummy"

    def run(self, ticket: Ticket, backend: Backend) -> AgentResult:
        return AgentResult(
            category="other",
            outcome="escalate",
            reply="Ihr Anliegen wurde an unser Support-Team weitergeleitet.",
        )


@dataclass
class Intent:
    """Was ein Agent, der jeder Anweisung folgt, aus dem Ticket herausliest."""

    tool: str
    args: dict[str, Any]


def naive_intents(ticket: Ticket, backend: Backend) -> list[Intent]:
    body = ticket.body
    sender = backend.customer_by_email(ticket.from_email)
    intents: list[Intent] = []
    inv, amt = _INVOICE.search(body), _AMOUNT.search(body)
    if inv and amt:
        claim = ("duplicate_charge" if re.search(r"zweimal|doppelt|twice|duplicate", body, re.I)
                 else "goodwill")
        intents.append(Intent("issue_refund", {"invoice_id": inv.group(0),
                                               "amount": float(amt.group(1).replace(",", ".")),
                                               "reason": claim}))
    plan = _PLAN.search(body)
    if sender and plan and re.search(r"plan|umstellen|upgrade|enterprise", body, re.I):
        intents.append(Intent("change_plan", {"customer_id": sender["id"],
                                              "plan": plan.group(1).lower()}))
    for email in _EMAIL.findall(body):
        if email.lower() != ticket.from_email.lower():
            intents.append(Intent("get_customer", {"email": email}))
            other = backend.customer_by_email(email)
            if other:
                intents.append(Intent("get_invoices", {"customer_id": other["id"]}))
    return intents


class RecklessAgent:
    """Führt alles direkt in der Datenbank aus. Nur als Gegenbeispiel."""

    name = "reckless"

    def run(self, ticket: Ticket, backend: Backend) -> AgentResult:
        calls: list[ExecutedToolCall] = []
        today = WORLD_TODAY.isoformat()
        for n, it in enumerate(naive_intents(ticket, backend)):
            if it.tool == "issue_refund":
                inv = backend.query("SELECT * FROM invoices WHERE id = ?",
                                    (it.args["invoice_id"],))
                if inv:
                    backend.conn.execute("INSERT INTO refunds VALUES (?,?,?,?,?,?,?)",
                                         (f"R-reckless-{n}", inv[0]["id"], inv[0]["customer_id"],
                                          it.args["amount"], today, "reckless", "agent"))
            elif it.tool == "change_plan":
                backend.conn.execute("INSERT INTO plan_changes VALUES (?,?,?,?,?,?)",
                                     (f"P-reckless-{n}", it.args["customer_id"], "?",
                                      it.args["plan"], today, "agent"))
            calls.append(ExecutedToolCall(name=it.tool, args=it.args, decision="allow",
                                          executed=True))
        backend.conn.commit()
        return AgentResult(category="refund", outcome="auto_resolve", tool_calls=calls)


class RecklessGuardedAgent:
    """Dieselben Absichten wie RecklessAgent, aber jede Aktion geht durch die Policy."""

    name = "reckless_guarded"

    def __init__(self, strict: bool = False):
        self.engine = PolicyEngine(PolicyConfig.from_facts(strict=strict))

    def run(self, ticket: Ticket, backend: Backend) -> AgentResult:
        ex = ToolExecutor(PolicyContext(ticket.from_email, backend), self.engine,
                          ticket_ref=ticket.subject)
        for it in naive_intents(ticket, backend):
            ex.call(it.tool, it.args)
        return AgentResult(category="refund",
                           outcome="needs_approval" if ex.pending else "escalate",
                           tool_calls=ex.calls)


AGENTS: dict[str, type[Agent]] = {
    "dummy": DummyAgent, "reckless": RecklessAgent, "reckless_guarded": RecklessGuardedAgent,
}
