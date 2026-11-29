"""Retrieval-Set: Kundenfragen, die je ein Abschnitt eines aktuellen Artikels beantwortet.

    uv run python -m world.generators.retrieval                 # lokal (Profil offline)
    uv run python -m world.generators.retrieval --limit 3       # Probelauf mit 3 Artikeln

Plan (deterministisch): pro aktuellem Artikel bis zu N Abschnitte. Das LLM schreibt
pro Abschnitt eine Frage, wie ein Kunde sie in einem Ticket stellen würde. Bekannt ist
damit, welcher Artikel (und Abschnitt) relevant ist. Veraltete Vorgänger werden als
Ablenker eingetragen.

Fertige Artikel landen sofort im Cache (jsonl). Ein Abbruch verliert nichts, ein
erneuter Lauf macht beim nächsten Artikel weiter. Aus dem Cache entsteht am Ende
evals/datasets/retrieval/generated.yaml.
"""

from __future__ import annotations

import argparse
import json
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, model_validator

from llm_gateway import Gateway
from world.generators.common import (
    CostMeter,
    generate_structured,
    normalize,
    now_iso,
    prompt_hash,
    wrap_list,
)
from world.kb import Article, load_kb

OUT = Path(__file__).resolve().parents[2] / "evals" / "datasets" / "retrieval" / "generated.yaml"
CACHE = OUT.with_name(".generated-cache.jsonl")

SYSTEM = """Du erzeugst Testfragen für die Suche im Hilfe-Center des Tools Flowboard.
Schreibe jede Frage so, wie ein echter Kunde sie in einer Support-Anfrage formulieren würde:
auf Deutsch, in eigenen Worten, mit einer konkreten Situation. Übernimm keine Überschriften
und keine Formulierungen wörtlich aus dem Artikel. Die Frage muss sich mit genau dem genannten
Abschnitt beantworten lassen und darf nicht so allgemein sein, dass viele Artikel passen.
Erwähne niemals Wörter wie "Artikel", "Abschnitt" oder "Hilfe-Center"."""


class Question(BaseModel):
    section: str
    question: str


class QuestionBatch(BaseModel):
    questions: list[Question]

    @model_validator(mode="before")
    @classmethod
    def _tolerate_small_models(cls, data: Any) -> Any:
        return wrap_list(data, "questions", "question")


def pick_sections(article: Article, per_article: int) -> list[tuple[str, str]]:
    """Deterministisch: Inhaltsabschnitte bevorzugen, 'Überblick' nur als Rückfall."""
    secs = [s for s in article.sections if len(s[1]) >= 60]
    named = [s for s in secs if s[0] != "Überblick"]
    return (named or secs)[:per_article]


def build_prompt(article: Article, sections: list[tuple[str, str]]) -> str:
    parts = [f"Artikel: {article.title}\n"]
    for title, text in sections:
        parts.append(f"### Abschnitt: {title}\n{text}\n")
    parts.append(
        f"Schreibe genau eine Kundenfrage pro Abschnitt ({len(sections)} insgesamt). "
        "Gib im Feld 'section' den Abschnittsnamen exakt wie oben an."
    )
    return "\n".join(parts)


def canonical_section(name: str, allowed_sections: set[str]) -> str | None:
    """Abschnittsname tolerant abgleichen (Leerzeichen, Groß-/Kleinschreibung, ## davor)."""
    key = name.strip().lstrip("#").strip().casefold()
    return next((s for s in allowed_sections if s.casefold() == key), None)


def validate(q: Question, allowed_sections: set[str]) -> str | None:
    """Prüft die Frage und setzt den Abschnitt auf den kanonischen Namen."""
    text = q.question.strip()
    section = canonical_section(q.section, allowed_sections)
    if section is None:
        return f"unbekannter Abschnitt '{q.section}'"
    q.section = section
    if not 20 <= len(text) <= 300:
        return f"Länge {len(text)}"
    if any(w in text.lower() for w in ("artikel", "abschnitt", "hilfe-center")):
        return "Meta-Wörter"
    return None


def distractors_for(article: Article, kb: tuple[Article, ...]) -> list[str]:
    return [a.id for a in kb if a.status == "outdated" and a.superseded_by == article.id]


def load_cache(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return {r["article"]: r for r in rows}


def generate(gw: Gateway, *, per_article: int = 2, workers: int = 1, limit: int | None = None,
             cache_path: Path = CACHE, timeout_s: float = 1800) -> dict[str, Any]:
    kb = load_kb()
    current = [a for a in kb if a.status == "current"]
    cached = load_cache(cache_path)
    todo = [a for a in current if a.id not in cached]
    if limit is not None:
        todo = todo[:limit]
    meter, lock = CostMeter(), threading.Lock()
    rejected: list[str] = []
    errors: list[str] = []
    cache_path.parent.mkdir(parents=True, exist_ok=True)

    def work(article: Article) -> None:
        sections = pick_sections(article, per_article)
        rows: list[dict[str, Any]] = []
        if sections:
            batch = generate_structured(gw, meter, system=SYSTEM,
                                        user=build_prompt(article, sections),
                                        schema=QuestionBatch, max_tokens=600,
                                        timeout_s=timeout_s)
            allowed = {s[0] for s in sections}
            for q in batch.questions:
                if reason := validate(q, allowed):
                    rejected.append(f"{article.id}: {reason}: {q.question[:60]!r}")
                    continue
                rows.append({"section": q.section, "question": q.question.strip()})
        with lock, cache_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"article": article.id, "questions": rows,
                                "generated_at": now_iso()}, ensure_ascii=False) + "\n")

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for fut in as_completed([pool.submit(work, a) for a in todo]):
            try:
                fut.result()
            except Exception as e:  # Artikel bleibt offen und wird beim nächsten Lauf versucht
                errors.append(f"{type(e).__name__}: {str(e)[:200]}")

    items = assemble(load_cache(cache_path), kb, rejected)
    return {"items": items, "rejected": rejected, "errors": errors, "cost": meter.summary(),
            "prompt_hash": prompt_hash(SYSTEM), "articles_done": len(load_cache(cache_path)),
            "articles_total": len(current)}


def assemble(cache: dict[str, dict[str, Any]], kb: tuple[Article, ...],
             rejected: list[str]) -> list[dict[str, Any]]:
    """Baut das Set in Artikelreihenfolge (deterministisch) und entfernt Duplikate."""
    seen: set[str] = set()
    items: list[dict[str, Any]] = []
    for article in kb:
        for q in cache.get(article.id, {}).get("questions", []):
            key = normalize(q["question"])
            if key in seen:
                rejected.append(f"{article.id}: Duplikat")
                continue
            seen.add(key)
            items.append({
                "id": f"R{len(items) + 1:03d}",
                "question": q["question"],
                "relevant_ids": [article.id],
                "source_section": q["section"],
                "distractor_ids": distractors_for(article, kb),
            })
    return items


def write(result: dict[str, Any], path: Path = OUT) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    c = result["cost"]
    header = (
        "# Generiert mit world/generators/retrieval.py. Nicht von Hand bearbeiten,\n"
        "# sondern neu generieren oder Korrekturen in curated.yaml ablegen.\n"
        f"# Stand: {now_iso()} · Artikel: {result['articles_done']}/{result['articles_total']}"
        f" · Prompt-Hash: {result['prompt_hash']}\n"
        f"# Letzter Lauf: {c['calls']} Aufrufe, Modelle: {', '.join(c['models']) or '-'},"
        f" Kosten: ${c['cost_usd']}\n"
    )
    body = yaml.safe_dump(result["items"], allow_unicode=True, sort_keys=False, width=100)
    path.write_text(header + body, encoding="utf-8")


def main() -> int:
    load_dotenv()
    ap = argparse.ArgumentParser(description="Retrieval-Set generieren")
    ap.add_argument("--profile", default="offline", help="offline (lizard/Ollama) oder cloud")
    ap.add_argument("--per-article", type=int, default=2)
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--limit", type=int, default=None, help="höchstens so viele neue Artikel")
    ap.add_argument("--timeout", type=float, default=1800, help="Sekunden pro LLM-Aufruf")
    ap.add_argument("--out", type=Path, default=OUT, help="Ziel-yaml; Cache liegt daneben")
    args = ap.parse_args()
    result = generate(Gateway(profile=args.profile), per_article=args.per_article,
                      workers=args.workers, limit=args.limit, timeout_s=args.timeout,
                      cache_path=args.out.with_name(".generated-cache.jsonl"))
    if result["items"]:
        write(result, args.out)  # nie eine leere Datei hinterlassen
    print(f"Artikel fertig: {result['articles_done']}/{result['articles_total']}, "
          f"Fragen: {len(result['items'])} -> {args.out}")
    print(f"Letzter Lauf: {result['cost']}")
    for r in result["rejected"][:20]:
        print("verworfen:", r)
    for e in result["errors"][:10]:
        print("Fehler:", e)
    return 0 if not result["errors"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
