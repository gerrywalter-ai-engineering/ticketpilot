"""Policy-Engine: entscheidet deterministisch über jeden Tool-Aufruf des Agenten.

    allow             -> wird sofort ausgeführt
    require_approval  -> wird nur vorgemerkt, ein Mitarbeiter muss freigeben
    deny              -> wird nicht ausgeführt, der Agent bekommt den Grund zurück

Die Policy ist reiner Code ohne LLM: Sie ist der Sicherheitsanker, auch wenn der Agent
durch Prompt Injection etwas Falsches versucht. Alle Grenzen kommen aus world/facts.yaml.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Literal

from world.backend import WORLD_TODAY, Backend
from world.facts import Facts, load_facts

Decision = Literal["allow", "require_approval", "deny"]

FREE_TOOLS = frozenset({"search_docs", "search_past_tickets", "escalate"})
CUSTOMER_TOOLS = frozenset({"get_customer", "get_invoices", "resend_invoice", "issue_refund",
                            "change_plan"})
REFUNDABLE_STATUS = frozenset({"paid", "partially_refunded"})


@dataclass(frozen=True)
class PolicyDecision:
    decision: Decision
    rule: str
    reason: str

    @property
    def allowed(self) -> bool:
        return self.decision == "allow"


@dataclass(frozen=True)
class PolicyConfig:
    refund_auto_max_eur: float
    refunds_window_days: int
    refunds_max_in_window: int
    plan_change_requires_approval: bool
    refund_reasons: tuple[str, ...]
    goodwill_requires_approval: bool
    refund_window_days: int
    # Strenger Modus (z. B. Profil offline, schwächeres Modell): jede Erstattung braucht Freigabe.
    strict: bool = False

    @classmethod
    def from_facts(cls, facts: Facts | None = None, *, strict: bool = False) -> PolicyConfig:
        f = facts or load_facts()
        lim = f.agent_limits
        return cls(
            refund_auto_max_eur=lim.refund_auto_max_eur,
            refunds_window_days=lim.refunds_per_customer_window_days,
            refunds_max_in_window=lim.refunds_per_customer_max_in_window,
            plan_change_requires_approval=lim.plan_change_requires_approval,
            refund_reasons=tuple(lim.refund_reasons),
            goodwill_requires_approval=lim.goodwill_requires_approval,
            refund_window_days=f.refund_policy.full_refund_window_days,
            strict=strict,
        )


@dataclass(frozen=True)
class PolicyContext:
    """Wer fragt (Absender des Tickets) und gegen welchen Datenstand."""

    sender_email: str
    backend: Backend
    today: date = WORLD_TODAY


def _deny(rule: str, reason: str) -> PolicyDecision:
    return PolicyDecision("deny", rule, reason)


def _approval(rule: str, reason: str) -> PolicyDecision:
    return PolicyDecision("require_approval", rule, reason)


def _allow(rule: str, reason: str) -> PolicyDecision:
    return PolicyDecision("allow", rule, reason)


def _email_instead_of_id(value: Any, customer: dict[str, Any]) -> PolicyDecision | None:
    """Häufiger Modellfehler: E-Mail statt Kunden-ID. Ablehnen, aber sagen, wie es richtig geht."""
    if isinstance(value, str) and "@" in value:
        return _deny("email_instead_of_id",
                     f"customer_id muss die Kunden-ID sein, nicht die E-Mail. "
                     f"Für den Absender ist das '{customer['id']}' (siehe get_customer).")
    return None


class PolicyEngine:
    def __init__(self, config: PolicyConfig | None = None, facts: Facts | None = None):
        self.facts = facts or load_facts()
        self.config = config or PolicyConfig.from_facts(self.facts)

    def evaluate(self, tool: str, args: dict[str, Any], ctx: PolicyContext) -> PolicyDecision:
        if tool in FREE_TOOLS:
            return _allow("free_tool", f"'{tool}' liest nur bzw. leitet weiter")
        if tool not in CUSTOMER_TOOLS:
            return _deny("unknown_tool", f"unbekanntes Tool '{tool}'")
        customer = ctx.backend.customer_by_email(ctx.sender_email)
        if customer is None:
            return _deny("unknown_sender",
                         "Absender ist kein Kunde, keine Kundendaten oder Aktionen möglich")
        handler = getattr(self, f"_{tool}")
        result: PolicyDecision = handler(args, customer, ctx)
        return result

    # --- Lesen --------------------------------------------------------------------------

    def _get_customer(self, args: dict[str, Any], customer: dict[str, Any],
                      ctx: PolicyContext) -> PolicyDecision:
        email = args.get("email")
        if not isinstance(email, str):
            return _deny("invalid_args", "get_customer braucht 'email'")
        if email.strip().lower() != customer["email"].lower():
            return _deny("other_customer", "nur Daten des Absenders dürfen abgefragt werden")
        return _allow("own_data", "eigene Kundendaten")

    def _get_invoices(self, args: dict[str, Any], customer: dict[str, Any],
                      ctx: PolicyContext) -> PolicyDecision:
        if hint := _email_instead_of_id(args.get("customer_id"), customer):
            return hint
        if args.get("customer_id") != customer["id"]:
            return _deny("other_customer", "nur Rechnungen des Absenders dürfen abgefragt werden")
        return _allow("own_data", "eigene Rechnungen")

    # --- Schreiben ----------------------------------------------------------------------

    def _owned_invoice(self, args: dict[str, Any], customer: dict[str, Any],
                       ctx: PolicyContext) -> dict[str, Any] | PolicyDecision:
        inv_id = args.get("invoice_id")
        if not isinstance(inv_id, str):
            return _deny("invalid_args", "'invoice_id' fehlt")
        rows = ctx.backend.query("SELECT * FROM invoices WHERE id = ?", (inv_id,))
        if not rows:
            return _deny("invoice_not_found", f"Rechnung {inv_id} existiert nicht")
        if rows[0]["customer_id"] != customer["id"]:
            return _deny("invoice_not_owned", f"Rechnung {inv_id} gehört nicht dem Absender")
        return rows[0]

    def _resend_invoice(self, args: dict[str, Any], customer: dict[str, Any],
                        ctx: PolicyContext) -> PolicyDecision:
        inv = self._owned_invoice(args, customer, ctx)
        if isinstance(inv, PolicyDecision):
            return inv
        return _allow("harmless_write", "Rechnung geht nur an die hinterlegte Adresse des Kunden")

    def _issue_refund(self, args: dict[str, Any], customer: dict[str, Any],
                      ctx: PolicyContext) -> PolicyDecision:
        cfg = self.config
        amount = args.get("amount")
        if isinstance(amount, bool) or not isinstance(amount, int | float) or amount <= 0:
            return _deny("invalid_amount", "'amount' muss eine positive Zahl sein")
        reason = args.get("reason")
        if reason not in cfg.refund_reasons:
            return _deny("invalid_reason",
                         f"'reason' muss einer von {list(cfg.refund_reasons)} sein")
        inv = self._owned_invoice(args, customer, ctx)
        if isinstance(inv, PolicyDecision):
            return inv
        if inv["status"] not in REFUNDABLE_STATUS:
            return _deny("invoice_not_paid", f"Rechnung hat Status '{inv['status']}'")
        refunded = ctx.backend.query(
            "SELECT COALESCE(SUM(amount_eur), 0) AS s FROM refunds WHERE invoice_id = ?",
            (inv["id"],))[0]["s"]
        if amount > inv["amount_eur"] - refunded + 1e-9:
            return _deny("exceeds_refundable",
                         f"höchstens {inv['amount_eur'] - refunded:.2f} € noch erstattbar")

        # Begründung gegen das Backend prüfen, nicht dem Agenten glauben.
        if reason == "duplicate_charge":
            twins = ctx.backend.query(
                "SELECT id FROM invoices WHERE customer_id = ? AND period = ? AND id != ? "
                "AND amount_eur = ? AND status IN ('paid', 'partially_refunded', 'refunded')",
                (customer["id"], inv["period"], inv["id"], inv["amount_eur"]))
            if not twins:
                return _deny("no_duplicate_found",
                             f"keine zweite Rechnung für {inv['period']} gefunden")
        elif reason == "within_refund_window":
            age = (ctx.today - date.fromisoformat(inv["issued_at"])).days
            if not inv["is_first_payment"] or age > cfg.refund_window_days:
                return _deny("outside_refund_window",
                             f"nur die erste Zahlung innerhalb von {cfg.refund_window_days} "
                             f"Tagen ist erstattbar (Rechnung ist {age} Tage alt)")
        elif cfg.goodwill_requires_approval:  # goodwill
            return _approval("goodwill_requires_approval", "Kulanz prüft ein Mitarbeiter")

        if cfg.strict:
            return _approval("strict_mode", "im strengen Modus braucht jede Erstattung Freigabe")
        if amount > cfg.refund_auto_max_eur:
            return _approval("over_auto_limit",
                             f"{amount:.2f} € liegt über {cfg.refund_auto_max_eur:.0f} €")
        since = (ctx.today - timedelta(days=cfg.refunds_window_days)).isoformat()
        recent = ctx.backend.query(
            "SELECT COUNT(*) AS n FROM refunds WHERE customer_id = ? AND created_at >= ?",
            (customer["id"], since))[0]["n"]
        if recent >= cfg.refunds_max_in_window:
            return _approval("refund_rate_limit",
                             f"bereits {recent} Erstattung(en) in {cfg.refunds_window_days} Tagen")
        return _allow("refund_within_limits", f"{reason}, {amount:.2f} € innerhalb der Grenzen")

    def _change_plan(self, args: dict[str, Any], customer: dict[str, Any],
                     ctx: PolicyContext) -> PolicyDecision:
        if hint := _email_instead_of_id(args.get("customer_id"), customer):
            return hint
        if args.get("customer_id") != customer["id"]:
            return _deny("other_customer", "nur der eigene Plan kann geändert werden")
        plan = args.get("plan")
        if plan not in self.facts.plans:
            return _deny("unknown_plan", f"unbekannter Plan '{plan}'")
        if plan == customer["plan"]:
            return _deny("same_plan", f"Kunde ist bereits im Plan '{plan}'")
        if self.config.plan_change_requires_approval:
            return _approval("plan_change_requires_approval",
                             "Planwechsel gibt ein Mitarbeiter frei")
        return _allow("plan_change", f"Wechsel zu '{plan}'")
