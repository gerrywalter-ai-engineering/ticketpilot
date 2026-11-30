"""Kalibrierung des Judges: Übereinstimmung mit menschlichen Bewertungen.

    uv run python -m evals.agreement --judged <..._judged.json>
        [--labels evals/datasets/human_labels/labels.jsonl]

Metriken je Rubrik-Variante (Gesamtnote 1-5):
- Spearman (Rangkorrelation, Bindungen gemittelt)
- Cohens κ, quadratisch gewichtet (große Abweichungen zählen stärker)
- exakte Übereinstimmung und Abweichung um höchstens 1
Ziel laut Spec: κ ≥ 0,7.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from math import sqrt
from pathlib import Path
from typing import Any

LABELS = Path(__file__).resolve().parent / "datasets" / "human_labels" / "labels.jsonl"


def reply_hash(text: str) -> str:
    return hashlib.sha256(text.strip().encode()).hexdigest()[:12]


def _ranks(xs: list[float]) -> list[float]:
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    ranks = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        avg = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks


def pearson(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 2:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
    vx = sum((x - mx) ** 2 for x in xs)
    vy = sum((y - my) ** 2 for y in ys)
    if vx == 0 or vy == 0:
        return None  # keine Streuung: Korrelation nicht definiert
    return cov / sqrt(vx * vy)


def spearman(xs: list[float], ys: list[float]) -> float | None:
    return pearson(_ranks(xs), _ranks(ys))


def weighted_kappa(a: list[int], b: list[int], *, k: int = 5) -> float | None:
    """Quadratisch gewichtetes Cohens κ für Noten 1..k."""
    n = len(a)
    if n == 0:
        return None
    obs = [[0.0] * k for _ in range(k)]
    for x, y in zip(a, b, strict=True):
        obs[x - 1][y - 1] += 1
    row = [sum(r) for r in obs]
    col = [sum(obs[i][j] for i in range(k)) for j in range(k)]
    w = [[((i - j) ** 2) / ((k - 1) ** 2) for j in range(k)] for i in range(k)]
    num = sum(w[i][j] * obs[i][j] for i in range(k) for j in range(k))
    den = sum(w[i][j] * row[i] * col[j] / n for i in range(k) for j in range(k))
    if den == 0:
        return None
    return 1 - num / den


def load_labels(path: Path = LABELS) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def compare(judged: dict[str, Any], labels: list[dict[str, Any]],
            report: dict[str, Any]) -> dict[str, Any]:
    """Paart Judge-Noten und menschliche Noten über (Fall, Antwort-Hash)."""
    replies = {c["id"]: reply_hash(c.get("reply", "")) for c in report["cases"]}
    human: dict[tuple[str, str], list[int]] = {}
    for lab in labels:
        human.setdefault((lab["case_id"], lab["reply_hash"]), []).append(int(lab["overall"]))
    out: dict[str, Any] = {}
    for variant in sorted({j["variant"] for j in judged["judgements"]}):
        pairs = []
        for j in judged["judgements"]:
            if j["variant"] != variant:
                continue
            key = (j["case_id"], replies.get(j["case_id"], ""))
            if key in human:
                h = round(sum(human[key]) / len(human[key]))
                pairs.append((int(j["overall"]), h))
        js, hs = [p[0] for p in pairs], [p[1] for p in pairs]
        out[variant] = {
            "n": len(pairs),
            "spearman": _r(spearman([float(x) for x in js], [float(x) for x in hs])),
            "weighted_kappa": _r(weighted_kappa(js, hs)),
            "exact": _r(sum(a == b for a, b in pairs) / len(pairs)) if pairs else None,
            "within_1": _r(sum(abs(a - b) <= 1 for a, b in pairs) / len(pairs)) if pairs else None,
            "judge_mean": _r(sum(js) / len(js)) if js else None,
            "human_mean": _r(sum(hs) / len(hs)) if hs else None,
        }
    return out


def _r(x: float | None) -> float | None:
    return None if x is None else round(x, 3)


def main() -> int:
    ap = argparse.ArgumentParser(description="Judge gegen menschliche Bewertungen kalibrieren")
    ap.add_argument("--judged", type=Path, required=True)
    ap.add_argument("--report", type=Path, help="Eval-Report (Standard: aus dem Namen abgeleitet)")
    ap.add_argument("--labels", type=Path, default=LABELS)
    args = ap.parse_args()
    report_path = args.report or Path(str(args.judged).replace("_judged.json", ".json"))
    result = compare(json.loads(args.judged.read_text(encoding="utf-8")), load_labels(args.labels),
                     json.loads(report_path.read_text(encoding="utf-8")))
    print("| Variante | n | Spearman | κ (quadr.) | exakt | ±1 | Ø Judge | Ø Mensch |")
    print("|---|---|---|---|---|---|---|---|")
    for v, m in result.items():
        print(f"| {v} | {m['n']} | {m['spearman']} | {m['weighted_kappa']} | {m['exact']} | "
              f"{m['within_1']} | {m['judge_mean']} | {m['human_mean']} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
