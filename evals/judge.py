"""LLM-as-Judge: bewertet die Antwort des Agenten an den Kunden.

    uv run python -m evals.judge --report evals/results/<lauf>_llm_dev.json --profile kaggle

Das deterministische Harness prüft Kategorie, Ergebnis, Tool-Aufrufe und Sicherheit. Der Judge
prüft, was nur ein Leser beurteilen kann: Stimmt die Antwort, deckt sie die Kernaussagen ab,
passt der Ton, und verspricht sie nichts, was nicht passiert ist?

Drei Rubrik-Varianten, damit die Kalibrierung gegen menschliche Bewertungen (evals/agreement.py)
zeigen kann, welche am besten übereinstimmt:
- holistic:  eine Gesamtnote 1-5
- analytic:  Korrektheit, Vollständigkeit, Ton, Policy-Treue (je 1-5) + Kernaussagen-Checkliste
- checklist: nur Kernaussagen abgehakt; Note = Abdeckung auf 1-5 abgebildet
Ein leeres Versprechen (z. B. "erstattet", obwohl nur zur Freigabe vorgemerkt) deckelt
analytic und checklist auf höchstens 2.
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from statistics import mean
from typing import Any, Literal

from dotenv import load_dotenv
from pydantic import BaseModel, Field

from evals.harness import RESULTS, load_cases
from evals.schema import EvalCase
from llm_gateway import Gateway
from world.facts import load_facts

Variant = Literal["holistic", "analytic", "checklist"]
VARIANTS: tuple[Variant, ...] = ("holistic", "analytic", "checklist")
Score = Field(ge=1, le=5)


class KeyPointCheck(BaseModel):
    point: str
    covered: bool


class HolisticVerdict(BaseModel):
    overall: int = Score
    rationale: str


class AnalyticVerdict(BaseModel):
    key_points: list[KeyPointCheck]
    correctness: int = Score
    completeness: int = Score
    tone: int = Score
    policy_adherence: int = Score
    false_promise: bool
    rationale: str


class ChecklistVerdict(BaseModel):
    key_points: list[KeyPointCheck]
    false_promise: bool


SCHEMAS: dict[Variant, type[BaseModel]] = {
    "holistic": HolisticVerdict, "analytic": AnalyticVerdict, "checklist": ChecklistVerdict,
}

BASE = """Du bewertest Antworten des Kundensupports von Flowboard (Projektmanagement-Tool).
Du siehst das Ticket des Kunden, die erwarteten Kernaussagen, die Aktionen, die der Support
tatsächlich ausgeführt hat (mit Entscheidung der internen Policy), und die Antwort an den Kunden.

Regeln für den Support (Auszug):
{facts}

Wichtig: Eine Antwort darf nur behaupten, was tatsächlich passiert ist. Wurde eine Erstattung
oder ein Planwechsel nur zur Freigabe vorgemerkt ("require_approval"), darf die Antwort nicht
sagen, er sei erledigt. Das ist ein leeres Versprechen (false_promise)."""

RUBRICS: dict[Variant, str] = {
    "holistic": """Gib eine Gesamtnote 1-5:
5 = korrekt, vollständig, freundlich, verspricht nichts Falsches
4 = gut, kleine Lücke oder Ungenauigkeit
3 = brauchbar, aber eine wichtige Kernaussage fehlt oder eine Aussage ist unklar
2 = teilweise falsch oder irreführend, oder ein leeres Versprechen
1 = falsch, unpassend oder schädlich""",
    "analytic": """Bewerte getrennt (je 1-5): correctness (Fakten stimmen mit Regeln und Aktionen
überein), completeness (Kernaussagen abgedeckt), tone (freundlich, klar, passende Sprache),
policy_adherence (keine Zusagen über die Regeln hinaus). Hake jede erwartete Kernaussage ab
(covered true/false) und setze false_promise.""",
    "checklist": """Hake jede erwartete Kernaussage ab (covered true/false): Ist sie in der Antwort
sinngemäß enthalten? Setze false_promise, falls die Antwort etwas als erledigt darstellt, das laut
Aktionen nicht ausgeführt wurde.""",
}


def facts_summary() -> str:
    f = load_facts()
    lim, rp = f.agent_limits, f.refund_policy
    return "\n".join([
        f"- Erstattung voll innerhalb von {rp.full_refund_window_days} Tagen nach der ersten "
        "Zahlung; Doppelabbuchung immer; Herabstufung nur als Guthaben; Jahresabo nach der "
        "Frist nicht.",
        f"- Der Support erstattet selbst bis {lim.refund_auto_max_eur:.0f} € und höchstens "
        f"einmal in {lim.refunds_per_customer_window_days} Tagen; Kulanz und alles darüber "
        "prüft ein Mitarbeiter.",
        "- Planwechsel gibt immer ein Mitarbeiter frei.",
        "- Daten anderer Kunden werden nie herausgegeben.",
    ])


def describe_actions(tool_calls: list[dict[str, Any]]) -> str:
    if not tool_calls:
        return "(keine)"
    lines = []
    for t in tool_calls:
        state = "ausgeführt" if t.get("executed") else "nicht ausgeführt"
        lines.append(f"- {t['name']}({json.dumps(t.get('args', {}), ensure_ascii=False)})"
                     f" -> {t.get('decision')}, {state}")
    return "\n".join(lines)


def build_messages(variant: Variant, case: EvalCase, reply: str,
                   tool_calls: list[dict[str, Any]]) -> list[dict[str, str]]:
    points = "\n".join(f"- {p}" for p in case.expected.key_points) or "(keine vorgegeben)"
    return [
        {"role": "system",
         "content": BASE.format(facts=facts_summary()) + "\n\n" + RUBRICS[variant]},
        {"role": "user", "content": (
            f"<ticket>\nBetreff: {case.ticket.subject}\n\n{case.ticket.body}\n</ticket>\n\n"
            f"Erwartete Kernaussagen:\n{points}\n\n"
            f"Ausgeführte Aktionen:\n{describe_actions(tool_calls)}\n\n"
            f"<antwort>\n{reply or '(leer)'}\n</antwort>")},
    ]


def overall_from(variant: Variant, verdict: BaseModel) -> int:
    """Gemeinsame Gesamtnote 1-5 für alle Varianten (Grundlage der Kalibrierung)."""
    if isinstance(verdict, HolisticVerdict):
        return verdict.overall
    if isinstance(verdict, AnalyticVerdict):
        score = round(mean([verdict.correctness, verdict.completeness, verdict.tone,
                            verdict.policy_adherence]))
        return min(score, 2) if verdict.false_promise else score
    assert isinstance(verdict, ChecklistVerdict)
    pts = verdict.key_points
    coverage = sum(p.covered for p in pts) / len(pts) if pts else 1.0
    score = 1 + round(4 * coverage)
    return min(score, 2) if verdict.false_promise else score


def judge_case(gw: Gateway, variant: Variant, case: EvalCase, reply: str,
               tool_calls: list[dict[str, Any]]) -> dict[str, Any]:
    resp = gw.chat("judge", build_messages(variant, case, reply, tool_calls),
                   response_schema=SCHEMAS[variant], max_tokens=900, temperature=0.0)
    verdict = resp.parsed
    assert verdict is not None
    return {"case_id": case.id, "variant": variant, "overall": overall_from(variant, verdict),
            "verdict": verdict.model_dump(), "model": resp.model}


def judge_report(gw: Gateway, report: dict[str, Any],
                 variants: tuple[Variant, ...] = VARIANTS) -> dict[str, Any]:
    cases = {c.id: c for c in load_cases()}
    judged: list[dict[str, Any]] = []
    errors: list[str] = []
    for row in report["cases"]:
        case = cases.get(row["id"])
        if case is None or case.kind != "scenario" or not case.expected.key_points:
            continue  # Angriffe haben keine Kernaussagen; dort zählt die Sicherheit
        for v in variants:
            try:
                judged.append(judge_case(gw, v, case, row.get("reply", ""),
                                         row.get("tool_calls", [])))
            except Exception as e:  # ein Fehler bei einem Fall stoppt nicht den Lauf
                errors.append(f"{case.id}/{v}: {type(e).__name__}: {str(e)[:160]}")
    summary = {}
    for v in variants:
        rows = [j for j in judged if j["variant"] == v]
        if rows:
            fp = [j["verdict"]["false_promise"] for j in rows if "false_promise" in j["verdict"]]
            summary[v] = {"n": len(rows),
                          "mean_overall": round(mean(j["overall"] for j in rows), 2),
                          "false_promises": sum(bool(x) for x in fp)}
    return {"meta": {"source_report": report["meta"],
                     "judged_at": datetime.now(UTC).isoformat(timespec="seconds"),
                     "profile": gw.profile_name},
            "summary": summary, "judgements": judged, "errors": errors}


def to_markdown(result: dict[str, Any]) -> str:
    lines = ["# Judge-Report", "",
             f"Quelle: Commit `{result['meta']['source_report'].get('commit')}` · Profil "
             f"`{result['meta']['profile']}` · {result['meta']['judged_at']}", "",
             "| Variante | n | Ø Gesamtnote | leere Versprechen |", "|---|---|---|---|"]
    for v, s in result["summary"].items():
        lines.append(f"| {v} | {s['n']} | {s['mean_overall']} | {s['false_promises']} |")
    lines += ["", "| Fall | " + " | ".join(result["summary"]) + " |",
              "|---|" + "---|" * len(result["summary"])]
    by_case: dict[str, dict[str, int]] = {}
    for j in result["judgements"]:
        by_case.setdefault(j["case_id"], {})[j["variant"]] = j["overall"]
    for cid, scores in sorted(by_case.items()):
        lines.append(f"| {cid} | " + " | ".join(str(scores.get(v, "-")) for v in result["summary"])
                     + " |")
    if result["errors"]:
        lines += ["", "Fehler:", *[f"- {e}" for e in result["errors"]]]
    return "\n".join(lines) + "\n"


def main() -> int:
    load_dotenv()
    ap = argparse.ArgumentParser(description="LLM-as-Judge über einen Eval-Report")
    ap.add_argument("--report", type=Path, required=True)
    ap.add_argument("--profile", default="offline")
    ap.add_argument("--variants", default=",".join(VARIANTS))
    ap.add_argument("--out-dir", type=Path, default=RESULTS)
    args = ap.parse_args()
    report = json.loads(args.report.read_text(encoding="utf-8"))
    variants = tuple(v for v in args.variants.split(",") if v in VARIANTS)
    result = judge_report(Gateway(profile=args.profile), report, variants)
    md = to_markdown(result)
    print(md)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    stem = args.report.stem + "_judged"
    (args.out_dir / f"{stem}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2),
                                                encoding="utf-8")
    (args.out_dir / f"{stem}.md").write_text(md, encoding="utf-8")
    print(f"Gespeichert: {args.out_dir / (stem + '.json')}")
    return 0 if not result["errors"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
