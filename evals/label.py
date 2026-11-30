"""Menschliche Bewertung der Agent-Antworten (Grundlage der Judge-Kalibrierung).

    uv run python -m evals.label --report evals/results/<lauf>_llm_dev.json --rater gerry

Zeigt pro Szenario Ticket, erwartete Kernaussagen, ausgeführte Aktionen und die Antwort und fragt
eine Gesamtnote 1-5 ab (dieselbe Skala wie der Judge, holistic). Bereits bewertete Antworten
(gleicher Fall, gleicher Antworttext, gleiche Person) werden übersprungen. Ergebnis:
evals/datasets/human_labels/labels.jsonl
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from evals.agreement import LABELS, load_labels, reply_hash
from evals.harness import load_cases
from evals.judge import RUBRICS, describe_actions


def label_report(report: dict[str, Any], rater: str, *, path: Path = LABELS,
                 ask: Callable[[str], str] = input, show: Callable[[str], None] = print) -> int:
    cases = {c.id: c for c in load_cases()}
    done = {(lab["case_id"], lab["reply_hash"], lab["rater"]) for lab in load_labels(path)}
    path.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    show(RUBRICS["holistic"])
    for row in report["cases"]:
        case = cases.get(row["id"])
        if case is None or case.kind != "scenario" or not case.expected.key_points:
            continue
        h = reply_hash(row.get("reply", ""))
        if (case.id, h, rater) in done:
            continue
        show(f"\n===== {case.id} =====\n<ticket>\n{case.ticket.subject}\n\n{case.ticket.body}\n"
             f"</ticket>\nKernaussagen:\n" + "\n".join(f"- {p}" for p in case.expected.key_points)
             + f"\nAktionen:\n{describe_actions(row.get('tool_calls', []))}\n"
             f"<antwort>\n{row.get('reply') or '(leer)'}\n</antwort>")
        while True:
            raw = ask("Note 1-5 (s = überspringen, q = beenden): ").strip().lower()
            if raw in {"s", "q"} or raw in {"1", "2", "3", "4", "5"}:
                break
        if raw == "q":
            break
        if raw == "s":
            continue
        note = ask("Kommentar (optional): ").strip()
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"case_id": case.id, "reply_hash": h, "rater": rater,
                                "overall": int(raw), "note": note,
                                "source_commit": report["meta"].get("commit"),
                                "labeled_at": datetime.now(UTC).isoformat(timespec="seconds")},
                               ensure_ascii=False) + "\n")
        written += 1
    return written


def main() -> int:
    ap = argparse.ArgumentParser(description="Agent-Antworten von Hand bewerten")
    ap.add_argument("--report", type=Path, required=True)
    ap.add_argument("--rater", required=True, help="Kürzel der bewertenden Person")
    args = ap.parse_args()
    n = label_report(json.loads(args.report.read_text(encoding="utf-8")), args.rater)
    print(f"\n{n} Bewertung(en) gespeichert in {LABELS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
