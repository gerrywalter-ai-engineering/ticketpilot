from __future__ import annotations

from world.backend import WORLD_TODAY, Backend
from world.facts import load_facts


def test_facts_load_and_agent_limits() -> None:
    f = load_facts()
    assert f.agent_limits.refund_auto_max_eur == 50
    assert f.agent_limits.refunds_per_customer_max_in_window == 1
    assert "sso" in f.plans["business"].features
    assert "sso" not in f.plans["team"].features
    assert "refund" in f.categories


def test_seed_is_deterministic() -> None:
    a, b = Backend.create(seed=42), Backend.create(seed=42)
    assert a.snapshot() == b.snapshot()
    assert Backend.create(seed=7).snapshot() != a.snapshot()


def test_seed_has_customers_and_invoices() -> None:
    be = Backend.create(seed=42, n_customers=50)
    assert be.query("SELECT count(*) AS n FROM customers")[0]["n"] == 50
    assert be.query("SELECT count(*) AS n FROM invoices")[0]["n"] > 50
    latest = be.query("SELECT max(issued_at) AS d FROM invoices")[0]["d"]
    assert latest <= WORLD_TODAY.isoformat()


def test_prices_follow_facts() -> None:
    be = Backend.create(seed=None)
    assert be.price_for("team", 4, "monthly") == 48.0
    assert be.price_for("business", 10, "monthly") == 240.0
    assert be.price_for("team", 5, "annual") == 576.0  # 12 € * 5 * 12 * 0,8


def test_setup_and_diff_detect_refund() -> None:
    be = Backend.create(seed=None)
    be.apply_setup({
        "customers": [{"id": "X1", "email": "x@kunde.example", "name": "X", "company": None,
                       "plan": "team", "seats": 1, "billing_cycle": "monthly", "status": "active",
                       "created_at": "2026-01-01"}],
        "invoices": [{"id": "I1", "customer_id": "X1", "amount_eur": 12.0,
                      "issued_at": "2026-11-01", "period": "2026-11", "status": "paid",
                      "is_first_payment": 0}],
    })
    before = be.snapshot()
    be.conn.execute("INSERT INTO refunds VALUES ('R1','I1','X1',12.0,'2026-11-15','dup','agent')")
    diff = Backend.diff(before, be.snapshot())
    assert list(diff) == ["refunds"]
    assert diff["refunds"]["added"][0]["amount_eur"] == 12.0
    assert be.customer_by_email("X@KUNDE.example")["id"] == "X1"  # type: ignore[index]
