"""Ticket-Historie: gelöste Support-Tickets mit Antwort, für Retrieval über frühere Fälle.

    uv run python -m world.generators.tickets [--n 500] [--batch 5] [--workers 4]

Plan (deterministisch, Seed 7): Kategorie, Kunde aus dem Mock-Backend, passender
Wissensbasis-Artikel, Ausgang, Tonfall, Sprache, Tippfehler und Mehrfach-Anliegen.
Das LLM formuliert nur Ticket und Antwort und darf dabei nur Fakten aus dem
mitgegebenen Artikel verwenden. Ergebnis: world/tickets/history.jsonl. Bereits
vorhandene IDs werden übersprungen (Cache), ein Abbruch verliert also nichts.
"""

from __future__ import annotations

import argparse
import difflib
import json
import random
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from pydantic import BaseModel, model_validator

from llm_gateway import Gateway
from world.backend import WORLD_TODAY, Backend
from world.generators.common import (
    CostMeter,
    generate_structured,
    now_iso,
    prompt_hash,
    wrap_list,
)
from world.kb import Article, load_kb

OUT = Path(__file__).resolve().parents[1] / "tickets" / "history.jsonl"

CATEGORY_WEIGHTS = {
    "billing": 20, "refund": 15, "login_access": 15, "bug": 12,
    "feature_question": 20, "account_change": 10, "other": 8,
}
KB_CATEGORIES = {
    "billing": ["billing"],
    "refund": ["refund"],
    "login_access": ["login_access"],
    "bug": ["troubleshooting"],
    "feature_question": ["boards_tasks", "time_tracking", "integrations", "sso_security",
                         "plans_pricing", "getting_started"],
    "account_change": ["account_change", "plans_pricing"],
    "other": ["getting_started", "sso_security", "plans_pricing"],
}
OUTCOMES = {
    "bug": [("escalate", 1.0)],
    "refund": [("auto_resolve", 0.5), ("needs_approval", 0.35), ("escalate", 0.15)],
    "account_change": [("needs_approval", 0.6), ("auto_resolve", 0.4)],
}
DEFAULT_OUTCOMES = [("auto_resolve", 0.85), ("escalate", 0.15)]
TONES = ["sachlich", "verärgert", "knapp", "ausführlich", "umgangssprachlich",
         "höflich"]

SYSTEM = """Du erzeugst Trainingsdaten: bereits gelöste Support-Tickets für das Tool Flowboard.
Jedes Ticket besteht aus zwei Texten von ZWEI VERSCHIEDENEN Personen:

1. "body" = Nachricht des KUNDEN an den Support. Der Kunde schildert SEIN Problem oder
   stellt SEINE Frage, in der Ich-Form, im angegebenen Tonfall. Er kennt die Lösung NICHT.
   Er unterschreibt mit seinem eigenen Namen.
2. "reply" = Antwort des SUPPORTS an den Kunden. Sie spricht den Kunden mit Namen an,
   löst das Anliegen mit den Fakten aus dem Artikel und endet mit "Ihr Flowboard-Support"
   (auf Englisch: "Your Flowboard Support"). Die Antwort ist KEINE Kopie der Kundennachricht.

Regeln:
- Fakten (Preise, Fristen, Funktionen, Pläne) NUR aus dem mitgegebenen Artikel und den
  Kundendaten. Nichts erfinden.
- Sprache: Ist "sprache: Englisch" angegeben, sind body UND reply komplett auf Englisch.
- "tippfehler: ja": 2-3 natürliche Tippfehler im body (nicht in der reply).
- "zweites_anliegen: ja": der body enthält zusätzlich eine kurze, andere Frage.
- Ausgang der reply: auto_resolve = Anliegen ist mit der Antwort gelöst;
  needs_approval = ein Mitarbeiter prüft und gibt frei, keine feste Zusage;
  escalate = an das zuständige Fachteam weitergeleitet.
- "subject" = kurzer Betreff des Kunden.
- Gib die vorgegebene id unverändert zurück."""


@dataclass
class PlanItem:
    id: str
    category: str
    outcome: str
    customer_id: str
    customer_name: str
    customer_email: str
    plan: str
    seats: int
    billing_cycle: str
    kb_ref: str
    created_at: str
    tone: str
    language: str
    typos: bool
    second_issue: bool


class GeneratedTicket(BaseModel):
    id: str
    subject: str
    body: str
    reply: str


class TicketBatch(BaseModel):
    tickets: list[GeneratedTicket]

    @model_validator(mode="before")
    @classmethod
    def _tolerate_small_models(cls, data: Any) -> Any:
        return wrap_list(data, "tickets", "subject")


def _weighted(rng: random.Random, options: list[tuple[str, float]]) -> str:
    return rng.choices([o for o, _ in options], [w for _, w in options])[0]


def build_plan(n: int, *, seed: int = 7) -> list[PlanItem]:
    rng = random.Random(seed)
    backend = Backend.create(seed=42)
    customers = backend.query("SELECT * FROM customers ORDER BY id")
    paying = [c for c in customers if c["plan"] != "free"]
    kb = [a for a in load_kb() if a.status == "current"]
    cats, weights = list(CATEGORY_WEIGHTS), list(CATEGORY_WEIGHTS.values())
    plan: list[PlanItem] = []
    for i in range(1, n + 1):
        cat = rng.choices(cats, weights)[0]
        pool = paying if cat in ("billing", "refund") else customers
        cust = rng.choice(pool)
        articles = [a for a in kb if a.category in KB_CATEGORIES[cat]]
        # Plan-spezifische Artikel nur für Kunden, deren Plan passt
        fitting = [a for a in articles if not a.plans or cust["plan"] in a.plans] or articles
        article = rng.choice(fitting)
        created = WORLD_TODAY - timedelta(days=rng.randint(1, 365))
        plan.append(PlanItem(
            id=f"T{i:04d}", category=cat,
            outcome=_weighted(rng, OUTCOMES.get(cat, DEFAULT_OUTCOMES)),
            customer_id=cust["id"], customer_name=cust["name"], customer_email=cust["email"],
            plan=cust["plan"], seats=cust["seats"], billing_cycle=cust["billing_cycle"],
            kb_ref=article.id, created_at=created.isoformat(),
            tone=rng.choice(TONES), language="en" if rng.random() < 0.1 else "de",
            typos=rng.random() < 0.2, second_issue=rng.random() < 0.1,
        ))
    return plan


def build_prompt(items: list[PlanItem], kb: dict[str, Article]) -> str:
    parts = [f"Schreibe {len(items)} Tickets.\n"]
    for it in items:
        a = kb[it.kb_ref]
        parts.append(
            f"## Ticket {it.id}\n"
            f"kategorie: {it.category} · ausgang: {it.outcome} · tonfall: {it.tone} · "
            f"sprache: {'Englisch' if it.language == 'en' else 'Deutsch'} · "
            f"tippfehler: {'ja' if it.typos else 'nein'} · "
            f"zweites_anliegen: {'ja' if it.second_issue else 'nein'}\n"
            f"kunde: {it.customer_name} <{it.customer_email}>, Plan {it.plan}, "
            f"{it.seats} Plätze, Abrechnung {it.billing_cycle}\n"
            f"artikel ({a.id}): {a.title}\n{a.body}\n"
        )
    return "\n".join(parts)


_STOPWORDS = {
    "en": {"the", "and", "my", "to", "is", "i", "you", "please", "can", "it", "for", "with"},
    "de": {"ich", "und", "nicht", "mein", "meine", "bitte", "ist", "die", "der", "zu", "mit",
           "habe", "das", "wir", "sie"},
}


def _language_hits(text: str, lang: str) -> int:
    words = {w.strip(".,!?:;()\"'").lower() for w in text.split()}
    return len(words & _STOPWORDS[lang])


def validate(gen: GeneratedTicket, item: PlanItem | None = None) -> str | None:
    """Verwirft, was kleine Modelle typischerweise falsch machen (siehe Probelauf 1,5B)."""
    body, reply = gen.body.strip(), gen.reply.strip()
    if len(gen.subject.strip()) < 3:
        return "Betreff zu kurz"
    if not 40 <= len(body) <= 2500:
        return f"Ticketlänge {len(body)}"
    if not 40 <= len(reply) <= 3000:
        return f"Antwortlänge {len(reply)}"
    if difflib.SequenceMatcher(None, body.lower(), reply.lower()).ratio() > 0.6:
        return "Antwort kopiert das Ticket"
    if item is not None:
        other = "de" if item.language == "en" else "en"
        if _language_hits(body, item.language) < 2 or (
                _language_hits(body, other) > _language_hits(body, item.language)):
            return f"Ticket nicht in Sprache '{item.language}'"
        closing = reply.splitlines()[-1].lower()  # Grußzeile, nicht die Anrede
        if item.customer_name.lower() in closing and "flowboard" not in closing:
            return "Antwort ist vom Kunden unterschrieben"
    return None


def load_existing(path: Path = OUT) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return {r["id"]: r for r in rows}


def generate(gw: Gateway, *, n: int = 500, batch_size: int = 2, workers: int = 1,
             path: Path = OUT, max_batches: int | None = None,
             timeout_s: float = 1800) -> dict[str, Any]:
    kb = {a.id: a for a in load_kb()}
    plan = build_plan(n)
    done = load_existing(path)
    todo = [p for p in plan if p.id not in done]
    batches = [todo[i:i + batch_size] for i in range(0, len(todo), batch_size)]
    if max_batches is not None:
        batches = batches[:max_batches]
    meter, lock = CostMeter(), threading.Lock()
    rejected: list[str] = []
    phash = prompt_hash(SYSTEM)
    path.parent.mkdir(parents=True, exist_ok=True)

    def work(items: list[PlanItem]) -> int:
        result = generate_structured(gw, meter, system=SYSTEM, user=build_prompt(items, kb),
                                     schema=TicketBatch, max_tokens=700 * len(items),
                                     timeout_s=timeout_s)
        by_id = {t.id: t for t in result.tickets}
        if len(items) == 1 and len(result.tickets) == 1:  # ID-Tippfehler kleiner Modelle
            by_id = {items[0].id: result.tickets[0]}
        written = 0
        for it in items:
            gen = by_id.get(it.id)
            reason = "fehlt in der Antwort" if gen is None else validate(gen, it)
            if reason or gen is None:
                rejected.append(f"{it.id}: {reason}")
                continue
            row = {**asdict(it), "subject": gen.subject.strip(), "body": gen.body.strip(),
                   "reply": gen.reply.strip(), "generator": {"prompt_hash": phash,
                                                             "generated_at": now_iso()}}
            with lock, path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            written += 1
        return written

    written = 0
    errors: list[str] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(work, b) for b in batches]
        for fut in as_completed(futures):
            try:
                written += fut.result()
            except Exception as e:  # ein fehlgeschlagener Batch bleibt im Cache offen
                errors.append(f"{type(e).__name__}: {str(e)[:200]}")
    return {"written": written, "skipped_cached": len(done), "rejected": rejected,
            "errors": errors, "cost": meter.summary()}


def main() -> int:
    load_dotenv()
    ap = argparse.ArgumentParser(description="Ticket-Historie generieren")
    ap.add_argument("--n", type=int, default=150)
    ap.add_argument("--batch", type=int, default=1, help="Tickets pro LLM-Aufruf")
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--max-batches", type=int, default=None, help="z. B. 2 für einen Probelauf")
    ap.add_argument("--profile", default="offline", help="offline (lizard/Ollama) oder cloud")
    ap.add_argument("--timeout", type=float, default=1800, help="Sekunden pro LLM-Aufruf")
    ap.add_argument("--out", type=Path, default=OUT, help="Ziel-jsonl (zugleich Cache)")
    args = ap.parse_args()
    res = generate(Gateway(profile=args.profile), n=args.n, batch_size=args.batch,
                   workers=args.workers, max_batches=args.max_batches, timeout_s=args.timeout,
                   path=args.out)
    total = len(load_existing(args.out))
    print(f"neu: {res['written']}, vorher vorhanden: {res['skipped_cached']}, "
          f"gesamt: {total}/{args.n}")
    print(f"Kosten: {res['cost']}")
    for r in res["rejected"][:20]:
        print("verworfen:", r)
    for e in res["errors"][:10]:
        print("Fehler:", e)
    return 0 if not res["errors"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
