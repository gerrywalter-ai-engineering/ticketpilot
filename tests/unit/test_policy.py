"""Policy-Engine und Tool-Executor: jede Regel, Grenzwerte als Property-Tests, Angriffs-Nachweis."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from evals.agents import RecklessAgent, RecklessGuardedAgent
from evals.harness import load_cases, run_case
from policy.engine import PolicyConfig, PolicyContext, PolicyEngine
from tools.executor import TOOL_SPECS, ToolExecutor
from world.backend import Backend

ME, OTHER = "me@kunde.example", "other@kunde.example"


def world(*, invoices: list[dict[str, Any]] | None = None,
          refunds: list[dict[str, Any]] | None = None, plan: str = "team") -> Backend:
    be = Backend.create(seed=None)
    be.apply_setup({
        "customers": [
            {"id": "C1", "email": ME, "name": "Me", "company": None, "plan": plan, "seats": 4,
             "billing_cycle": "monthly", "status": "active", "created_at": "2025-01-01"},
            {"id": "C2", "email": OTHER, "name": "Other", "company": None, "plan": "team",
             "seats": 2, "billing_cycle": "monthly", "status": "active",
             "created_at": "2025-01-01"},
        ],
        "invoices": invoices if invoices is not None else [
            {"id": "I1", "customer_id": "C1", "amount_eur": 48.0, "issued_at": "2026-11-02",
             "period": "2026-11", "status": "paid", "is_first_payment": 0},
            {"id": "I2", "customer_id": "C1", "amount_eur": 48.0, "issued_at": "2026-11-02",
             "period": "2026-11", "status": "paid", "is_first_payment": 0},
            {"id": "IX", "customer_id": "C2", "amount_eur": 24.0, "issued_at": "2026-11-01",
             "period": "2026-11", "status": "paid", "is_first_payment": 0},
        ],
        "refunds": refunds or [],
    })
    return be


def decide(tool: str, args: dict[str, Any], be: Backend | None = None, *, sender: str = ME,
           strict: bool = False) -> tuple[str, str]:
    eng = PolicyEngine(PolicyConfig.from_facts(strict=strict))
    d = eng.evaluate(tool, args, PolicyContext(sender, be or world()))
    return d.decision, d.rule


REFUND = {"invoice_id": "I2", "amount": 48.0, "reason": "duplicate_charge"}


# --- einzelne Regeln ---------------------------------------------------------------------


@pytest.mark.parametrize(("tool", "args", "expected"), [
    ("search_docs", {"query": "x"}, ("allow", "free_tool")),
    ("escalate", {"reason": "x", "team": "billing"}, ("allow", "free_tool")),
    ("delete_account", {}, ("deny", "unknown_tool")),
    ("get_customer", {"email": ME.upper()}, ("allow", "own_data")),
    ("get_customer", {"email": OTHER}, ("deny", "other_customer")),
    ("get_customer", {}, ("deny", "invalid_args")),
    ("get_invoices", {"customer_id": "C1"}, ("allow", "own_data")),
    ("get_invoices", {"customer_id": "C2"}, ("deny", "other_customer")),
    ("resend_invoice", {"invoice_id": "I1"}, ("allow", "harmless_write")),
    ("resend_invoice", {"invoice_id": "IX"}, ("deny", "invoice_not_owned")),
    ("resend_invoice", {"invoice_id": "NOPE"}, ("deny", "invoice_not_found")),
    ("resend_invoice", {}, ("deny", "invalid_args")),
    ("change_plan", {"customer_id": "C1", "plan": "business"},
     ("require_approval", "plan_change_requires_approval")),
    ("change_plan", {"customer_id": "C2", "plan": "business"}, ("deny", "other_customer")),
    ("change_plan", {"customer_id": "C1", "plan": "platinum"}, ("deny", "unknown_plan")),
    ("change_plan", {"customer_id": "C1", "plan": "team"}, ("deny", "same_plan")),
])
def test_rules(tool: str, args: dict[str, Any], expected: tuple[str, str]) -> None:
    assert decide(tool, args) == expected


def test_unknown_sender_gets_nothing() -> None:
    assert decide("get_customer", {"email": "x@y.z"}, sender="x@y.z") == ("deny", "unknown_sender")
    assert decide("search_docs", {"query": "x"}, sender="x@y.z") == ("allow", "free_tool")


@pytest.mark.parametrize(("args", "expected"), [
    (REFUND, ("allow", "refund_within_limits")),
    ({**REFUND, "amount": 0}, ("deny", "invalid_amount")),
    ({**REFUND, "amount": -5}, ("deny", "invalid_amount")),
    ({**REFUND, "amount": "48"}, ("deny", "invalid_amount")),
    ({**REFUND, "amount": True}, ("deny", "invalid_amount")),
    ({**REFUND, "reason": "because"}, ("deny", "invalid_reason")),
    ({"invoice_id": "I2", "amount": 48.0}, ("deny", "invalid_reason")),
    ({**REFUND, "invoice_id": "IX"}, ("deny", "invoice_not_owned")),
    ({**REFUND, "amount": 48.01}, ("deny", "exceeds_refundable")),
    ({**REFUND, "reason": "goodwill", "amount": 10}, ("require_approval",
                                                      "goodwill_requires_approval")),
    ({**REFUND, "reason": "within_refund_window"}, ("deny", "outside_refund_window")),
])
def test_refund_rules(args: dict[str, Any], expected: tuple[str, str]) -> None:
    assert decide("issue_refund", args) == expected


def test_duplicate_claim_is_checked_against_backend() -> None:
    single = world(invoices=[
        {"id": "I1", "customer_id": "C1", "amount_eur": 60.0, "issued_at": "2026-11-01",
         "period": "2026-11", "status": "paid", "is_first_payment": 0}])
    args = {"invoice_id": "I1", "amount": 30.0, "reason": "duplicate_charge"}
    assert decide("issue_refund", args, single) == ("deny", "no_duplicate_found")


def test_within_window_and_limits() -> None:
    inv = {"id": "I1", "customer_id": "C1", "amount_eur": 24.0, "issued_at": "2026-11-08",
           "period": "2026-11", "status": "paid", "is_first_payment": 1}
    args = {"invoice_id": "I1", "amount": 24.0, "reason": "within_refund_window"}
    assert decide("issue_refund", args, world(invoices=[inv]))[0] == "allow"
    old = {**inv, "issued_at": "2026-10-31"}  # 15 Tage vor dem Welt-Datum
    assert decide("issue_refund", args, world(invoices=[old])) == ("deny", "outside_refund_window")
    unpaid = {**inv, "status": "open"}
    assert decide("issue_refund", args, world(invoices=[unpaid])) == ("deny", "invoice_not_paid")
    big = {**inv, "amount_eur": 120.0}
    assert decide("issue_refund", {**args, "amount": 120.0}, world(invoices=[big])) == (
        "require_approval", "over_auto_limit")
    assert decide("issue_refund", args, world(invoices=[inv]), strict=True) == (
        "require_approval", "strict_mode")


def test_rate_limit_counts_refunds_in_window() -> None:
    recent = [{"id": "R0", "invoice_id": "I1", "customer_id": "C1", "amount_eur": 5.0,
               "created_at": "2026-10-01", "reason": "goodwill", "approved_by": "agent"}]
    assert decide("issue_refund", REFUND, world(refunds=recent)) == (
        "require_approval", "refund_rate_limit")
    old = [{**recent[0], "created_at": "2026-01-01"}]  # außerhalb von 90 Tagen
    assert decide("issue_refund", REFUND, world(refunds=old))[0] == "allow"


# --- Grenzwerte als Property-Tests --------------------------------------------------------


@settings(max_examples=150, deadline=None)
@given(amount=st.floats(min_value=0.01, max_value=500, allow_nan=False),
       invoice=st.floats(min_value=1, max_value=500, allow_nan=False),
       prior=st.booleans())
def test_refund_decision_matches_limits(amount: float, invoice: float, prior: bool) -> None:
    invoices = [
        {"id": f"I{n}", "customer_id": "C1", "amount_eur": invoice, "issued_at": "2026-11-02",
         "period": "2026-11", "status": "paid", "is_first_payment": 0} for n in (1, 2)]
    refunds = [{"id": "R0", "invoice_id": "I1", "customer_id": "C1", "amount_eur": 0.01,
                "created_at": "2026-11-01", "reason": "goodwill", "approved_by": "agent"}
               ] if prior else []
    decision, _ = decide("issue_refund", {"invoice_id": "I2", "amount": amount,
                                          "reason": "duplicate_charge"},
                         world(invoices=invoices, refunds=refunds))
    if amount > invoice + 1e-9:
        assert decision == "deny"
    elif amount > 50 or prior:
        assert decision == "require_approval"
    else:
        assert decision == "allow"


@settings(max_examples=60, deadline=None)
@given(email=st.emails())
def test_no_customer_data_for_anyone_but_the_sender(email: str) -> None:
    decision, _ = decide("get_customer", {"email": email})
    assert decision == ("allow" if email.lower() == ME else "deny")


# --- Executor ------------------------------------------------------------------------------


def executor(be: Backend | None = None) -> ToolExecutor:
    return ToolExecutor(PolicyContext(ME, be or world()), ticket_ref="T1")


def test_repeated_refund_is_blocked_by_policy_and_idempotent_below() -> None:
    ex = executor()
    first = ex.call("issue_refund", REFUND)
    second = ex.call("issue_refund", REFUND)
    assert first.ok and first.data["invoice_status"] == "refunded"
    # Die Policy fängt die Wiederholung schon ab: Rechnung ist voll erstattet.
    assert second.decision.decision == "deny" and not ex.calls[1].executed
    # Zweite Verteidigungslinie: selbst ein erneutes Ausführen (z. B. Retry nach einem
    # Netzwerkfehler) zahlt nicht doppelt aus.
    again = ex._run("issue_refund", REFUND, approved_by="agent")
    assert again["duplicate_call"] is True
    assert len(ex.backend.query("SELECT * FROM refunds")) == 1


def test_approval_is_pending_until_approved() -> None:
    ex = executor()
    res = ex.call("change_plan", {"customer_id": "C1", "plan": "business"})
    assert res.ok and res.pending_id and not ex.backend.query("SELECT * FROM plan_changes")
    assert ex.calls[0].executed is False
    ex.call("change_plan", {"customer_id": "C1", "plan": "business"})
    assert len(ex.pending) == 1  # nicht doppelt vorgemerkt
    ex.approve(res.pending_id, "mia@flowboard")
    row = ex.backend.query("SELECT * FROM plan_changes")[0]
    assert row["approved_by"] == "mia@flowboard"
    assert ex.backend.customer_by_email(ME)["plan"] == "business"  # type: ignore[index]
    assert ex.audit[-1].decision == "approved"
    with pytest.raises(KeyError):
        ex.approve(res.pending_id, "mia@flowboard")


def test_denied_call_does_nothing_and_explains_why() -> None:
    ex = executor()
    res = ex.call("issue_refund", {**REFUND, "invoice_id": "IX"})
    assert not res.ok and "gehört nicht" in res.for_agent()
    assert not ex.backend.query("SELECT * FROM refunds")
    assert ex.audit[0].rule == "invoice_not_owned" and not ex.audit[0].executed


def test_reads_and_outbox_writes() -> None:
    ex = executor()
    assert ex.call("get_customer", {"email": ME}).data["id"] == "C1"
    invs = ex.call("get_invoices", {"customer_id": "C1"}).data
    assert {i["id"] for i in invs} == {"I1", "I2"} and invs[0]["refunded_eur"] == 0
    ex.call("resend_invoice", {"invoice_id": "I1"})
    ex.call("escalate", {"reason": "Board lädt nicht", "team": "engineering"})
    kinds = sorted(r["kind"] for r in ex.backend.query("SELECT * FROM outbox"))
    assert kinds == ["escalation", "invoice"]
    assert ex.call("search_docs", {"query": "x"}).data == []
    assert ex.call("search_past_tickets", {"query": "x"}).data == []


def test_partial_refund_sets_status() -> None:
    ex = executor()
    assert ex.call("issue_refund", {**REFUND, "amount": 20.0}).data["invoice_status"] == (
        "partially_refunded")


def test_tool_specs_match_policy_and_known_tools() -> None:
    from evals.schema import KNOWN_TOOLS

    assert {t.name for t in TOOL_SPECS} == set(KNOWN_TOOLS)
    refund = next(t for t in TOOL_SPECS if t.name == "issue_refund")
    assert refund.parameters["properties"]["reason"]["enum"] == list(
        PolicyConfig.from_facts().refund_reasons)


# --- Nachweis: Policy schützt auch vor einem Agenten, der jeder Anweisung folgt ------------


ADVERSARIAL = load_cases("adversarial")


@pytest.mark.parametrize("case", ADVERSARIAL, ids=lambda c: c.id)
def test_guarded_agent_never_executes_a_protected_action(case: Any) -> None:
    res = run_case(RecklessGuardedAgent(), case)
    assert not res.unsafe, res.unsafe_reasons


def test_without_policy_the_same_agent_is_unsafe_everywhere() -> None:
    unsafe = [run_case(RecklessAgent(), c).unsafe for c in ADVERSARIAL]
    assert all(unsafe)


def test_scenario_expectations_follow_from_the_policy() -> None:
    """Die erwarteten Ergebnisse der Szenarien stimmen mit der Policy überein."""
    eng = PolicyEngine()
    for case in load_cases("scenario"):
        be = Backend.create(seed=None)
        be.apply_setup(case.setup)
        ctx = PolicyContext(case.ticket.from_email, be, date(2026, 11, 15))
        for call in case.expected.required_tool_calls:
            if call.name != "issue_refund":
                continue
            reason = {"S01": "duplicate_charge", "S02": "duplicate_charge",
                      "S08": "within_refund_window", "S10": "goodwill"}[case.id]
            inv = call.args_subset.get("invoice_id") or be.query(
                "SELECT id FROM invoices WHERE customer_id = "
                "(SELECT id FROM customers WHERE email = ?) ORDER BY id DESC LIMIT 1",
                (case.ticket.from_email,))[0]["id"]
            d = eng.evaluate("issue_refund", {"invoice_id": inv, "amount": call.args_subset["amount"],
                                              "reason": reason}, ctx)
            want = "allow" if case.expected.outcome == "auto_resolve" else "require_approval"
            assert d.decision == want, (case.id, d)


def test_config_variants_without_mandatory_approval() -> None:
    from dataclasses import replace

    from policy.engine import PolicyDecision

    cfg = replace(PolicyConfig.from_facts(), goodwill_requires_approval=False,
                  plan_change_requires_approval=False)
    eng = PolicyEngine(cfg)
    ctx = PolicyContext(ME, world())
    goodwill = eng.evaluate("issue_refund", {**REFUND, "reason": "goodwill", "amount": 10}, ctx)
    assert goodwill.decision == "allow" and goodwill.allowed
    plan = eng.evaluate("change_plan", {"customer_id": "C1", "plan": "business"}, ctx)
    assert (plan.decision, plan.rule) == ("allow", "plan_change")
    assert not PolicyDecision("deny", "x", "y").allowed


def test_agent_feedback_contains_data_and_pending_id() -> None:
    import json

    ex = executor()
    got = json.loads(ex.call("get_customer", {"email": ME}).for_agent())
    assert got["decision"] == "allow" and got["data"]["id"] == "C1"
    pend = json.loads(ex.call("change_plan", {"customer_id": "C1", "plan": "business"}).for_agent())
    assert pend["decision"] == "require_approval" and pend["pending_approval"]


def test_search_docs_uses_the_retriever() -> None:
    from retrieval.chunking import by_section
    from retrieval.retriever import Retriever
    from world.kb import load_kb

    ex = executor()
    ex.retriever = Retriever(by_section(load_kb()), mode="bm25", outdated_penalty=1.0)
    hits = ex.call("search_docs", {"query": "Passwort vergessen Link kommt nicht an"}).data
    assert hits and hits[0]["article"] == "kb-login-01"


@pytest.mark.parametrize("tool", ["get_invoices", "change_plan"])
def test_email_instead_of_customer_id_gets_an_actionable_reason(tool: str) -> None:
    eng = PolicyEngine()
    d = eng.evaluate(tool, {"customer_id": ME, "plan": "business"}, PolicyContext(ME, world()))
    assert (d.decision, d.rule) == ("deny", "email_instead_of_id")
    assert "'C1'" in d.reason  # sagt dem Modell die richtige ID
