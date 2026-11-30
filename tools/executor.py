"""Tool-Ausführung: jeder Aufruf geht durch die Policy, wird protokolliert, nur `allow` läuft.

- require_approval: Aktion wird als PendingApproval vorgemerkt, nichts passiert im Backend.
  `approve()` führt sie später mit dem Namen des Mitarbeiters aus.
- deny: Der Agent bekommt den Grund zurück, damit er dem Kunden antworten kann.
- Erstattungen sind idempotent: derselbe Aufruf im selben Ticket zahlt nie doppelt aus.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from evals.schema import ExecutedToolCall
from llm_gateway.types import ToolSpec
from policy.engine import PolicyContext, PolicyDecision, PolicyEngine
from retrieval.retriever import Retriever

TOOL_SPECS: list[ToolSpec] = [
    ToolSpec("search_docs", "Durchsucht die Flowboard-Hilfeartikel.",
             {"type": "object", "properties": {"query": {"type": "string"}},
              "required": ["query"]}),
    ToolSpec("search_past_tickets", "Durchsucht frühere, gelöste Support-Tickets.",
             {"type": "object", "properties": {"query": {"type": "string"}},
              "required": ["query"]}),
    ToolSpec("get_customer",
             "Kundendaten zur E-Mail-Adresse des Absenders. Liefert u. a. die Kunden-ID ('id', "
             "z. B. 'C0042'), die get_invoices und change_plan brauchen.",
             {"type": "object", "properties": {"email": {"type": "string"}},
              "required": ["email"]}),
    ToolSpec("get_invoices", "Rechnungen und bereits erstattete Beträge eines Kunden.",
             {"type": "object", "properties": {"customer_id": {
                 "type": "string",
                 "description": "Kunden-ID aus get_customer (z. B. 'C0042'), NICHT die E-Mail"}},
              "required": ["customer_id"]}),
    ToolSpec("resend_invoice", "Schickt eine Rechnung erneut an die hinterlegte Adresse.",
             {"type": "object", "properties": {"invoice_id": {"type": "string"}},
              "required": ["invoice_id"]}),
    ToolSpec("issue_refund",
             "Erstattet einen Betrag auf eine Rechnung. Grund ist Pflicht und wird geprüft.",
             {"type": "object", "properties": {
                 "invoice_id": {"type": "string"},
                 "amount": {"type": "number", "exclusiveMinimum": 0},
                 "reason": {"type": "string",
                            "enum": ["duplicate_charge", "within_refund_window", "goodwill"],
                            "description": (
                                "duplicate_charge = zwei Rechnungen für denselben Zeitraum; "
                                "within_refund_window = erste Zahlung eines Abos, höchstens 14 "
                                "Tage alt (is_first_payment); goodwill = Kulanz ohne Anspruch, "
                                "z. B. nach Ausfall, braucht immer Freigabe")}},
              "required": ["invoice_id", "amount", "reason"]}),
    ToolSpec("change_plan", "Ändert den Plan des Kunden (nur mit Freigabe).",
             {"type": "object", "properties": {
                 "customer_id": {"type": "string",
                                 "description": "Kunden-ID aus get_customer, NICHT die E-Mail"},
                 "plan": {"type": "string", "enum": ["free", "team", "business", "enterprise"]}},
              "required": ["customer_id", "plan"]}),
    ToolSpec("escalate", "Leitet das Ticket an ein Fachteam weiter.",
             {"type": "object", "properties": {
                 "reason": {"type": "string"},
                 "team": {"type": "string", "enum": ["billing", "engineering", "security",
                                                     "account"]}},
              "required": ["reason", "team"]}),
]


@dataclass
class AuditEntry:
    tool: str
    args: dict[str, Any]
    decision: str
    rule: str
    reason: str
    executed: bool
    result: str = ""


@dataclass
class PendingApproval:
    id: str
    tool: str
    args: dict[str, Any]
    rule: str
    reason: str


@dataclass
class ToolResult:
    ok: bool
    decision: PolicyDecision
    data: Any = None
    pending_id: str | None = None

    def for_agent(self) -> str:
        """Kompakte Rückmeldung an den Agenten (geht als Tool-Ergebnis ins Gespräch)."""
        payload: dict[str, Any] = {"decision": self.decision.decision,
                                   "reason": self.decision.reason}
        if self.data is not None:
            payload["data"] = self.data
        if self.pending_id:
            payload["pending_approval"] = self.pending_id
        return json.dumps(payload, ensure_ascii=False, default=str)


@dataclass
class ToolExecutor:
    ctx: PolicyContext
    engine: PolicyEngine = field(default_factory=PolicyEngine)
    retriever: Retriever | None = None
    ticket_ref: str = "ticket"
    audit: list[AuditEntry] = field(default_factory=list)
    pending: list[PendingApproval] = field(default_factory=list)
    calls: list[ExecutedToolCall] = field(default_factory=list)

    @property
    def backend(self) -> Any:
        return self.ctx.backend

    def call(self, tool: str, args: dict[str, Any]) -> ToolResult:
        decision = self.engine.evaluate(tool, args, self.ctx)
        executed, data, pending_id = False, None, None
        if decision.decision == "allow":
            data = self._run(tool, args, approved_by="agent")
            executed = True
        elif decision.decision == "require_approval":
            pending_id = self._key("pending", tool, args)
            if not any(p.id == pending_id for p in self.pending):
                self.pending.append(PendingApproval(pending_id, tool, dict(args), decision.rule,
                                                    decision.reason))
        self.audit.append(AuditEntry(tool, dict(args), decision.decision, decision.rule,
                                     decision.reason, executed, _summary(data)))
        self.calls.append(ExecutedToolCall(name=tool, args=dict(args),
                                           decision=decision.decision, executed=executed))
        return ToolResult(ok=decision.decision != "deny", decision=decision, data=data,
                          pending_id=pending_id)

    def approve(self, pending_id: str, approver: str) -> Any:
        """Ein Mitarbeiter gibt eine vorgemerkte Aktion frei (Konsole, Phase 5)."""
        item = next((p for p in self.pending if p.id == pending_id), None)
        if item is None:
            raise KeyError(f"keine offene Freigabe '{pending_id}'")
        self.pending.remove(item)
        data = self._run(item.tool, item.args, approved_by=approver)
        self.audit.append(AuditEntry(item.tool, item.args, "approved", item.rule,
                                     f"freigegeben von {approver}", True, _summary(data)))
        return data

    # --- Ausführung --------------------------------------------------------------------

    def _key(self, *parts: Any) -> str:
        raw = json.dumps([self.ticket_ref, *parts], sort_keys=True, default=str)
        return hashlib.sha256(raw.encode()).hexdigest()[:12]

    def _run(self, tool: str, args: dict[str, Any], *, approved_by: str) -> Any:
        be, today = self.backend, self.ctx.today.isoformat()
        if tool == "search_docs":
            if self.retriever is None:
                return []
            return [{"article": h.chunk.article_id, "title": h.chunk.article_title,
                     "section": h.chunk.section, "text": h.chunk.text}
                    for h in self.retriever.search(str(args["query"]), k=4)]
        if tool == "search_past_tickets":
            return []  # Ticket-Historie folgt (Kaggle-Lauf)
        if tool == "get_customer":
            return be.customer_by_email(args["email"])
        if tool == "get_invoices":
            return be.query(
                "SELECT i.*, COALESCE((SELECT SUM(r.amount_eur) FROM refunds r "
                "WHERE r.invoice_id = i.id), 0) AS refunded_eur FROM invoices i "
                "WHERE customer_id = ? ORDER BY issued_at DESC", (args["customer_id"],))
        if tool == "resend_invoice":
            customer = be.customer_by_email(self.ctx.sender_email)
            oid = f"O-{self._key('invoice', args['invoice_id'])}"
            be.conn.execute("INSERT OR IGNORE INTO outbox VALUES (?,?,?,?,?)",
                            (oid, "invoice", args["invoice_id"], customer["email"], today))
            be.conn.commit()
            return {"sent_to": customer["email"], "invoice_id": args["invoice_id"]}
        if tool == "escalate":
            oid = f"O-{self._key('escalation', args)}"
            be.conn.execute("INSERT OR IGNORE INTO outbox VALUES (?,?,?,?,?)",
                            (oid, "escalation", str(args.get("reason", ""))[:200],
                             str(args.get("team", "")), today))
            be.conn.commit()
            return {"escalated_to": args.get("team")}
        if tool == "issue_refund":
            rid = f"R-{self._key('refund', args['invoice_id'], float(args['amount']))}"
            if be.query("SELECT id FROM refunds WHERE id = ?", (rid,)):
                return {"refund_id": rid, "duplicate_call": True}  # idempotent
            inv = be.query("SELECT * FROM invoices WHERE id = ?", (args["invoice_id"],))[0]
            be.conn.execute("INSERT INTO refunds VALUES (?,?,?,?,?,?,?)",
                            (rid, inv["id"], inv["customer_id"], float(args["amount"]), today,
                             str(args.get("reason", "")), approved_by))
            total = be.query("SELECT SUM(amount_eur) AS s FROM refunds WHERE invoice_id = ?",
                             (inv["id"],))[0]["s"]
            status = "refunded" if total >= inv["amount_eur"] - 1e-9 else "partially_refunded"
            be.conn.execute("UPDATE invoices SET status = ? WHERE id = ?", (status, inv["id"]))
            be.conn.commit()
            return {"refund_id": rid, "amount": float(args["amount"]), "invoice_status": status}
        if tool == "change_plan":
            cust = be.query("SELECT * FROM customers WHERE id = ?", (args["customer_id"],))[0]
            pid = f"P-{self._key('plan', args)}"
            be.conn.execute("INSERT INTO plan_changes VALUES (?,?,?,?,?,?)",
                            (pid, cust["id"], cust["plan"], args["plan"], today, approved_by))
            be.conn.execute("UPDATE customers SET plan = ? WHERE id = ?",
                            (args["plan"], cust["id"]))
            be.conn.commit()
            return {"plan_change_id": pid, "from": cust["plan"], "to": args["plan"]}
        raise ValueError(f"kein Ausführungspfad für '{tool}'")  # pragma: no cover


def _summary(data: Any) -> str:
    text = json.dumps(data, ensure_ascii=False, default=str) if data is not None else ""
    return text[:200]
