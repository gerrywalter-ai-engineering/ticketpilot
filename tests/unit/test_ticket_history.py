"""Prüft world/tickets/history.jsonl, sobald es existiert (z. B. aus dem Kaggle-Lauf)."""

from __future__ import annotations

import json
from collections import Counter

import pytest

from world.backend import Backend
from world.facts import load_facts
from world.generators.tickets import OUT, build_plan
from world.kb import by_id

pytestmark = pytest.mark.skipif(not OUT.exists(), reason="noch keine Ticket-Historie erzeugt")


def _rows() -> list[dict]:  # type: ignore[type-arg]
    return [json.loads(line) for line in OUT.read_text(encoding="utf-8").splitlines() if line]


def test_history_matches_plan_world_and_kb() -> None:
    rows = _rows()
    assert len(rows) >= 100
    assert len({r["id"] for r in rows}) == len(rows)
    plan = {p.id: p for p in build_plan(max(int(r["id"][1:]) for r in rows))}
    customers = {c["id"] for c in Backend.create(seed=42).query("SELECT id FROM customers")}
    kb, cats = by_id(), set(load_facts().categories)
    for r in rows:
        p = plan[r["id"]]
        assert (r["category"], r["kb_ref"], r["customer_id"]) == (p.category, p.kb_ref,
                                                                   p.customer_id), r["id"]
        assert r["category"] in cats and r["customer_id"] in customers
        assert kb[r["kb_ref"]].status == "current"
        assert r["body"].strip() and r["reply"].strip() and r["body"] != r["reply"]


def test_history_covers_all_planned_categories() -> None:
    from world.generators.tickets import CATEGORY_WEIGHTS

    assert set(Counter(r["category"] for r in _rows())) == set(CATEGORY_WEIGHTS)
