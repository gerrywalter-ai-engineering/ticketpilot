"""Generatoren mit Fake-Gateway: Plan, Validierung, Duplikate, Cache, ohne Netz."""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from llm_gateway.config import GatewayConfig
from llm_gateway.router import Gateway
from llm_gateway.types import RawResult, Usage
from tests.conftest import FakeAdapter
from world.generators import retrieval, tickets
from world.kb import by_id


def fake_gateway(config: GatewayConfig, responder: Any, calls: int) -> tuple[Gateway, FakeAdapter]:
    fake = FakeAdapter("openai", script=[responder] * calls)
    adapters = {name: FakeAdapter(name) for name in config.providers}
    adapters["openai"] = fake
    return Gateway(config, "cloud", adapters=dict(adapters), sleep=lambda _s: None), fake


def _raw(payload: dict[str, Any]) -> RawResult:
    return RawResult(text=json.dumps(payload, ensure_ascii=False), tool_calls=[],
                     usage=Usage(100, 50), cost_usd=0.0001)


# --- Retrieval -----------------------------------------------------------------------


def retrieval_responder(**kw: Any) -> RawResult:
    user = kw["messages"][-1]["content"]
    sections = re.findall(r"^### Abschnitt: (.+)$", user, re.MULTILINE)
    title = re.search(r"^Artikel: (.+)$", user, re.MULTILINE).group(1)  # type: ignore[union-attr]
    qs = [{"section": s, "question": f"Wie funktioniert {s} bei {title}, wenn ich das brauche?"}
          for s in sections]
    return _raw({"questions": qs})


def test_retrieval_generation_with_fake(config: GatewayConfig, tmp_path: Path) -> None:
    gw, fake = fake_gateway(config, retrieval_responder, 200)
    res = retrieval.generate(gw, per_article=2, workers=2, cache_path=tmp_path / "c.jsonl")
    items = res["items"]
    assert len(items) >= 100
    assert len({i["id"] for i in items}) == len(items)
    kb = by_id()
    for it in items:
        art = kb[it["relevant_ids"][0]]
        assert art.status == "current"
        assert it["source_section"] in {s for s, _ in art.sections}
    pricing = [i for i in items if i["relevant_ids"] == ["kb-plans-01"]]
    assert pricing and pricing[0]["distractor_ids"] == ["kb-old-01"]
    assert res["cost"]["calls"] == len(fake.calls)


def test_retrieval_validation_and_dedupe(config: GatewayConfig, tmp_path: Path) -> None:
    def bad(**kw: Any) -> RawResult:
        user = kw["messages"][-1]["content"]
        s = re.findall(r"^### Abschnitt: (.+)$", user, re.MULTILINE)
        return _raw({"questions": [
            {"section": s[0], "question": "Was steht in diesem Artikel über das Thema genau?"},
            {"section": "Erfunden", "question": "Eine Frage zu einem Abschnitt, den es nicht gibt?"},
            {"section": s[0], "question": "Gleiche Frage für alle Seiten, bitte beantworten!"},
        ]})

    gw, _ = fake_gateway(config, bad, 200)
    res = retrieval.generate(gw, per_article=1, workers=1, cache_path=tmp_path / "c.jsonl")
    assert len(res["items"]) == 1  # nur die erste Kopie der immer gleichen Frage
    reasons = " ".join(res["rejected"])
    assert "Meta-Wörter" in reasons and "unbekannter Abschnitt" in reasons and "Duplikat" in reasons


# --- Tickets ----------------------------------------------------------------------------


def ticket_responder(**kw: Any) -> RawResult:
    user = kw["messages"][-1]["content"]
    blocks = re.findall(r"^## Ticket (T\d{4})\n(.*?)(?=^## Ticket |\Z)", user, re.M | re.S)
    out = []
    for i, block in blocks:
        en = "sprache: Englisch" in block
        body = (f"Hi support, I have a question about my account ({i}). Can you help me please?"
                if en else f"Hallo Support, ich habe eine Frage zu meinem Konto ({i}). Danke!")
        reply = ("Thanks for reaching out, this is now sorted on our side. Your Flowboard Support"
                 if en else "Vielen Dank, wir haben das geprüft und erledigt. Ihr Flowboard-Support")
        out.append({"id": i, "subject": f"Frage {i}", "body": body, "reply": reply})
    return _raw({"tickets": out})


def test_ticket_plan_is_deterministic_and_consistent() -> None:
    a, b = tickets.build_plan(200), tickets.build_plan(200)
    assert a == b
    assert len({p.id for p in a}) == 200
    cats = Counter(p.category for p in a)
    assert set(cats) == set(tickets.CATEGORY_WEIGHTS)
    kb = by_id()
    for p in a:
        art = kb[p.kb_ref]
        assert art.status == "current"
        assert art.category in tickets.KB_CATEGORIES[p.category]
        if p.category in ("billing", "refund"):
            assert p.plan != "free"
        if p.category == "bug":
            assert p.outcome == "escalate"
    assert any(p.language == "en" for p in a) and any(p.typos for p in a)


def test_ticket_generation_writes_and_caches(config: GatewayConfig, tmp_path: Path) -> None:
    out = tmp_path / "history.jsonl"
    gw, fake = fake_gateway(config, ticket_responder, 10)
    res = tickets.generate(gw, n=20, batch_size=5, workers=2, path=out)
    assert res["written"] == 20 and not res["errors"]
    rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert sorted(r["id"] for r in rows) == [f"T{i:04d}" for i in range(1, 21)]
    assert {"subject", "body", "reply", "kb_ref", "customer_id", "generator"} <= set(rows[0])
    assert len(fake.calls) == 4

    # Zweiter Lauf: alles im Cache, kein einziger LLM-Aufruf.
    gw2, fake2 = fake_gateway(config, ticket_responder, 10)
    res2 = tickets.generate(gw2, n=20, batch_size=5, workers=2, path=out)
    assert res2["written"] == 0 and res2["skipped_cached"] == 20
    assert fake2.calls == []


def test_ticket_validation_rejects_and_missing_ids(config: GatewayConfig, tmp_path: Path) -> None:
    def partial(**kw: Any) -> RawResult:
        user = kw["messages"][-1]["content"]
        ids = re.findall(r"^## Ticket (T\d{4})$", user, re.MULTILINE)
        return _raw({"tickets": [
            {"id": ids[0], "subject": "Kurzes Ticket", "body": "zu kurz", "reply": "auch kurz"},
        ]})

    gw, _ = fake_gateway(config, partial, 2)
    res = tickets.generate(gw, n=5, batch_size=5, workers=1, path=tmp_path / "h.jsonl")
    assert res["written"] == 0
    assert sum("fehlt" in r for r in res["rejected"]) == 4
    assert sum("Ticketlänge" in r for r in res["rejected"]) == 1


def test_retrieval_cache_resumes_without_new_calls(config: GatewayConfig, tmp_path: Path) -> None:
    cache = tmp_path / "c.jsonl"
    gw, fake = fake_gateway(config, retrieval_responder, 200)
    first = retrieval.generate(gw, per_article=1, workers=1, limit=3, cache_path=cache)
    assert first["articles_done"] == 3 and len(fake.calls) == 3
    gw2, fake2 = fake_gateway(config, retrieval_responder, 200)
    second = retrieval.generate(gw2, per_article=1, workers=1, limit=2, cache_path=cache)
    assert second["articles_done"] == 5 and len(fake2.calls) == 2  # nur die 2 neuen
    assert [i["id"] for i in second["items"]][:3] == [i["id"] for i in first["items"]]


def test_generators_default_to_local_profile() -> None:
    import inspect

    assert '"offline"' in inspect.getsource(retrieval.main)
    assert '"offline"' in inspect.getsource(tickets.main)


def test_batches_tolerate_formats_of_small_models() -> None:
    q = {"section": "Ablauf", "question": "Wie lange kann ich das Team-Abo kostenlos testen?"}
    assert len(retrieval.QuestionBatch.model_validate([q, q]).questions) == 2  # nackte Liste
    assert len(retrieval.QuestionBatch.model_validate(q).questions) == 1       # einzelnes Objekt
    t = {"id": "T0001", "subject": "Hallo", "body": "x" * 50, "reply": "y" * 50}
    assert tickets.TicketBatch.model_validate([t]).tickets[0].id == "T0001"
    assert tickets.TicketBatch.model_validate(t).tickets[0].id == "T0001"
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):  # Unsinn bleibt Unsinn
        retrieval.QuestionBatch.model_validate({"foo": "bar"})


def test_section_names_are_matched_tolerantly() -> None:
    allowed = {"Unterstützte Quellen", "So geht's"}
    q = retrieval.Question(section="  unterstützte quellen", question="Kann ich meine Trello-Boards übernehmen?")
    assert retrieval.validate(q, allowed) is None
    assert q.section == "Unterstützte Quellen"
    q2 = retrieval.Question(section="## So geht's", question="Wie ordne ich die Spalten beim Import zu?")
    assert retrieval.validate(q2, allowed) is None and q2.section == "So geht's"
    bad = retrieval.Question(section="SSO", question="Was ist der Unterschied zu Single Sign-On?")
    assert retrieval.validate(bad, allowed) == "unbekannter Abschnitt 'SSO'"


def test_ticket_validation_catches_small_model_mistakes() -> None:
    item = tickets.build_plan(1)[0]
    de_item = item.__class__(**{**item.__dict__, "language": "de"})
    good = tickets.GeneratedTicket(
        id=item.id, subject="Kündigung zurücknehmen",
        body="Hallo, ich habe gestern gekündigt und möchte das zurücknehmen. Geht das noch? Gruß",
        reply=f"Hallo {item.customer_name}, das geht unter Einstellungen → Abrechnung. Ihr Flowboard-Support")
    assert tickets.validate(good, de_item) is None
    copy = good.model_copy(update={"reply": good.body})
    assert tickets.validate(copy, de_item) == "Antwort kopiert das Ticket"
    signed = good.model_copy(update={"reply": "Das geht in den Einstellungen unter Abrechnung, "
                                              f"dort zurücknehmen. Viele Grüße, {item.customer_name}"})
    assert tickets.validate(signed, de_item) == "Antwort ist vom Kunden unterschrieben"
    en_item = item.__class__(**{**item.__dict__, "language": "en"})
    assert tickets.validate(good, en_item) == "Ticket nicht in Sprache 'en'"


def test_ticket_defaults_are_150_single_ticket_calls() -> None:
    import inspect

    src = inspect.getsource(tickets.main)
    assert 'default=150' in src and '"--batch", type=int, default=1' in src
