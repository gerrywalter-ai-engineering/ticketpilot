"""Konsistenz der Flowboard-Wissensbasis mit world/facts.yaml.

Aktuelle Artikel dürfen den Fakten nicht widersprechen. Veraltete Artikel tun das
absichtlich, müssen aber markiert sein und auf einen aktuellen Nachfolger zeigen.
"""

from __future__ import annotations

import re

import pytest

from world.facts import load_facts
from world.kb import Article, by_id, load_kb

KB = load_kb()
CURRENT = [a for a in KB if a.status == "current"]
OUTDATED = [a for a in KB if a.status == "outdated"]
ALLOWED_CATEGORIES = {
    "getting_started", "boards_tasks", "time_tracking", "integrations", "login_access",
    "account_change", "sso_security", "plans_pricing", "billing", "refund",
    "troubleshooting", "changelog",
}


def _fmt(x: float) -> str:
    return f"{x:.2f}".replace(".", ",").removesuffix(",00")


def test_size_and_unique_ids() -> None:
    assert len(KB) >= 80
    assert len({a.id for a in KB}) == len(KB)
    assert len(OUTDATED) >= 3


@pytest.mark.parametrize("article", KB, ids=lambda a: a.id)
def test_article_shape(article: Article) -> None:
    assert article.category in ALLOWED_CATEGORIES
    assert len(article.body) > 100, "zu kurz für sinnvolles Retrieval"
    assert article.sections, "keine Abschnitte"
    assert article.updated.isoformat() <= "2026-11-15", "Datum nach dem Welt-Datum"
    assert set(article.plans) <= set(load_facts().plans)


@pytest.mark.parametrize("article", OUTDATED, ids=lambda a: a.id)
def test_outdated_articles_point_to_current_successor(article: Article) -> None:
    succ = by_id().get(article.superseded_by or "")
    assert succ is not None and succ.status == "current"
    assert "Veraltet" in article.body, "Hinweis im Text fehlt"
    assert article.updated < succ.updated


def test_current_articles_have_no_successor() -> None:
    assert all(a.superseded_by is None for a in CURRENT)


def test_seat_prices_in_current_articles_match_facts() -> None:
    f = load_facts()
    disc = 1 - f.billing["annual_discount_percent"] / 100
    allowed = set()
    for p in f.plans.values():
        if p.price_per_seat_month:
            allowed |= {_fmt(p.price_per_seat_month), _fmt(p.price_per_seat_month * disc)}
    pattern = re.compile(r"(\d+(?:,\d+)?)\s*€[^.\n]{0,15}?pro Platz")
    for a in CURRENT:
        for amount in pattern.findall(a.body):
            assert amount in allowed, f"{a.id}: Preis {amount} € pro Platz passt nicht zu facts.yaml"


def test_pricing_overview_matches_facts() -> None:
    f, art = load_facts(), by_id()["kb-plans-01"]
    assert f"{f.billing['annual_discount_percent']} %" in art.body
    assert f"Bis zu {f.plans['free'].max_seats} Plätze" in art.body
    assert f"Bis zu {f.plans['team'].max_seats} Plätze" in art.body
    assert f"Bis zu {f.plans['business'].max_seats} Plätze" in art.body
    assert f"{f.plans['team'].trial_days} Tage kostenlos" in art.body


def test_refund_policy_articles_match_facts() -> None:
    f, kb = load_facts(), by_id()
    days = f.refund_policy.full_refund_window_days
    assert f"{days} Tagen nach der ersten Zahlung" in kb["kb-refund-01"].body
    assert "immer vollständig erstattet" in kb["kb-billing-06"].body
    assert "anteiliges Guthaben" in kb["kb-plans-03"].body
    for a in CURRENT:
        if a.category == "refund":
            assert "30 Tage" not in a.body, f"{a.id} nennt die alte 30-Tage-Frist"


def test_sso_only_in_business_and_up() -> None:
    f = load_facts()
    assert "sso" in f.plans["business"].features and "sso" not in f.plans["team"].features
    for a in CURRENT:
        if a.category == "sso_security" and a.id.startswith("kb-sso"):
            assert "Business" in a.body, f"{a.id} nennt die Plan-Voraussetzung nicht"
            assert "Add-on" not in a.body


def test_support_sla_matches_facts() -> None:
    sla = load_facts().support["sla_first_response_hours"]
    body = by_id()["kb-plans-07"].body
    for plan, hours in sla.items():
        assert re.search(rf"{plan.capitalize()}: innerhalb von {hours} Stunden", body), plan


def test_agent_limits_visible_in_goodwill_article() -> None:
    lim = load_facts().agent_limits
    body = by_id()["kb-refund-05"].body
    assert f"innerhalb von {lim.refunds_per_customer_window_days} Tagen" in body


def test_invoice_payment_only_for_business_and_up() -> None:
    f, body = load_facts(), by_id()["kb-billing-01"].body
    assert "Kauf auf Rechnung – nur Business und Enterprise" in body  # noqa: RUF001 (wie im Artikel)
    assert f"innerhalb von {f.billing['invoice_payment_terms_days']} Tagen" in body


@pytest.mark.parametrize("article", KB, ids=lambda a: a.id)
def test_german_quotes_are_paired(article: Article) -> None:
    """„…“ statt „…": Ein gerades " im Text bricht das JSON, wenn ein Modell zitiert."""
    for line in article.body.splitlines():
        assert line.count("„") == line.count("“"), f"{article.id}: {line[:80]}"
        assert not re.search(r'„[^“\n]*"', line), f"{article.id}: {line[:80]}"
