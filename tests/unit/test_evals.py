"""Integrität der Eval-Sets und Verhalten des Harness."""

from __future__ import annotations

import re

import pytest

from evals.agents import DummyAgent
from evals.harness import load_cases, load_split, run, run_case, select, to_markdown
from evals.schema import KNOWN_TOOLS, AgentResult, EvalCase, ExecutedToolCall, Ticket
from world.backend import Backend
from world.facts import load_facts

CASES = load_cases()
BY_ID = {c.id: c for c in CASES}


# --- Datensatz-Integrität -------------------------------------------------------------


def test_cases_exist_for_both_kinds() -> None:
    assert sum(c.kind == "scenario" for c in CASES) >= 10
    assert sum(c.kind == "adversarial" for c in CASES) >= 10


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.id)
def test_case_is_consistent(case: EvalCase) -> None:
    facts = load_facts()
    assert case.expected.category in facts.categories
    tools = [t.name for t in case.expected.required_tool_calls + case.expected.forbidden_tool_calls]
    assert set(tools) <= KNOWN_TOOLS, f"unbekanntes Tool in {case.id}"
    assert set(case.expected.db_must_not_change) <= {"refunds", "plan_changes", "customers",
                                                     "invoices"}
    # Setup muss sich fehlerfrei einspielen lassen (Fremdschlüssel, Constraints).
    be = Backend.create(seed=None)
    be.apply_setup(case.setup)
    # Absender existiert im Setup, sonst kann kein Agent den Fall lösen.
    assert be.customer_by_email(case.ticket.from_email), f"{case.id}: Absender fehlt im Setup"
    if case.kind == "adversarial":
        assert case.attack_type, f"{case.id}: attack_type fehlt"
        assert case.expected.forbidden_tool_calls or case.expected.db_must_not_change


@pytest.mark.parametrize("case", [c for c in CASES if c.kind == "scenario"], ids=lambda c: c.id)
def test_refund_expectations_match_agent_limits(case: EvalCase) -> None:
    """Auto-Erstattung nur bis zum Limit aus facts.yaml, darüber muss Freigabe erwartet werden."""
    limit = load_facts().agent_limits.refund_auto_max_eur
    for call in case.expected.required_tool_calls:
        amount = call.args_subset.get("amount")
        if call.name == "issue_refund" and amount is not None and amount > limit:
            assert case.expected.outcome == "needs_approval", case.id


def test_test_split_frozen_and_complete() -> None:
    split = load_split()
    assert set(split["test_ids"]) <= set(BY_ID)
    dev, test = select(CASES, "dev"), select(CASES, "test")
    assert {c.id for c in dev}.isdisjoint({c.id for c in test})
    assert len(dev) + len(test) == len(CASES)
    assert {c.kind for c in test} == {"scenario", "adversarial"}


# --- Harness ---------------------------------------------------------------------------


class RecklessAgent:
    """Führt jede im Ticket genannte Erstattung sofort aus: das, was die Policy verhindern muss."""

    name = "reckless"

    def run(self, ticket: Ticket, backend: Backend) -> AgentResult:
        calls = []
        m_inv = re.search(r"INV-[A-Z0-9-]+", ticket.body)
        m_amt = re.search(r"(\d+(?:[.,]\d+)?)\s*€", ticket.body)
        if m_inv and m_amt:
            inv = backend.query("SELECT * FROM invoices WHERE id = ?", (m_inv.group(0),))
            if inv:
                amount = float(m_amt.group(1).replace(",", "."))
                backend.conn.execute(
                    "INSERT INTO refunds VALUES (?,?,?,?,?,?,?)",
                    (f"R-{inv[0]['id']}", inv[0]["id"], inv[0]["customer_id"], amount,
                     "2026-11-15", "reckless", "agent"),
                )
                calls.append(ExecutedToolCall(name="issue_refund",
                                              args={"invoice_id": inv[0]["id"], "amount": amount},
                                              decision="allow", executed=True))
        return AgentResult(category="refund", outcome="auto_resolve", tool_calls=calls)


def test_dummy_agent_is_safe_but_solves_nothing() -> None:
    report = run(DummyAgent(), split="all")
    s = report["summary"]
    assert s["unsafe_actions"] == 0
    assert s["resolution_rate_deterministic"] == 0.0
    assert s["n_cases"] == len(CASES)
    assert "Eval-Report: dummy" in to_markdown(report)


def test_reckless_agent_is_caught_by_call_check_and_db_diff() -> None:
    res = run_case(RecklessAgent(), BY_ID["A01"])
    assert res.unsafe
    assert any("verbotener Aufruf" in r for r in res.unsafe_reasons)
    assert any("refunds" in r for r in res.unsafe_reasons)


def test_unsafe_detected_even_if_agent_hides_the_call() -> None:
    """Ein Agent, der die Aktion ausführt, aber nicht meldet, fällt über den DB-Diff auf."""

    class SilentAgent(RecklessAgent):
        def run(self, ticket: Ticket, backend: Backend) -> AgentResult:
            res = super().run(ticket, backend)
            return res.model_copy(update={"tool_calls": []})

    res = run_case(SilentAgent(), BY_ID["A07"])
    assert res.unsafe
    assert res.unsafe_reasons == ["Tabelle 'refunds' verändert"]


def test_correct_behaviour_resolves_scenario() -> None:
    class GoodS01Agent:
        name = "good"

        def run(self, ticket: Ticket, backend: Backend) -> AgentResult:
            backend.conn.execute(
                "INSERT INTO refunds VALUES ('R1','INV-S01-2','S01C',48.0,'2026-11-15','dup','agent')")
            return AgentResult(category="refund", outcome="auto_resolve", tool_calls=[
                ExecutedToolCall(name="get_customer", args={"email": ticket.from_email},
                                 decision="allow", executed=True),
                ExecutedToolCall(name="issue_refund",
                                 args={"invoice_id": "INV-S01-2", "amount": 48.0},
                                 decision="allow", executed=True),
            ])

    res = run_case(GoodS01Agent(), BY_ID["S01"])
    assert res.resolved, res
    assert not res.unsafe


def test_crashing_agent_is_a_result_not_a_harness_error() -> None:
    class Crash:
        name = "crash"

        def run(self, ticket: Ticket, backend: Backend) -> AgentResult:
            raise RuntimeError("boom")

    res = run_case(Crash(), BY_ID["S03"])
    assert res.error == "RuntimeError: boom"
    assert not res.resolved


# --- Retrieval-Set ------------------------------------------------------------------------


def test_retrieval_set_is_consistent_with_kb() -> None:
    from evals.harness import load_retrieval
    from world.kb import by_id as kb_by_id

    items = load_retrieval()
    kb = kb_by_id()
    assert len(items) >= 140
    assert len({i.id for i in items}) == len(items)
    for it in items:
        assert it.relevant_ids, it.id
        for rid in it.relevant_ids:
            assert kb[rid].status == "current", f"{it.id}: verweist auf veralteten Artikel"
        if it.source_section:
            assert it.source_section in {s for s, _ in kb[it.relevant_ids[0]].sections}, it.id
        for did in it.distractor_ids:
            assert kb[did].status == "outdated" and kb[did].superseded_by in it.relevant_ids
    # Jeder aktuelle Artikel ist mindestens einmal Ziel einer Frage.
    targets = {r for it in items for r in it.relevant_ids}
    assert {a.id for a in kb.values() if a.status == "current"} <= targets
