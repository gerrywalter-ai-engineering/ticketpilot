"""Retrieval-Eval über evals/datasets/retrieval (148 Fragen).

    uv run python -m evals.retrieval_eval                    # alle Varianten, Profil offline
    uv run python -m evals.retrieval_eval --modes bm25       # ohne Embeddings

Hauptmetrik ist Recall@k auf Artikelebene (siehe datasets/retrieval/README.md:
Artikel-Labels sind verlässlich, Abschnitts-Labels nur zu ~85 %).
"""

from __future__ import annotations

import argparse
import json
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any

from dotenv import load_dotenv

from evals.harness import RESULTS, _git_commit, load_retrieval
from evals.schema import RetrievalItem
from llm_gateway import Gateway
from retrieval.retriever import Hit, Retriever, articles_in_order


@dataclass
class RetrievalMetrics:
    variant: str
    n: int
    recall_at_1: float
    recall_at_3: float
    recall_at_5: float
    mrr_at_10: float
    section_recall_at_5: float
    distractor_at_5: float | None
    latency_ms_p50: float


def evaluate(items: list[RetrievalItem], search: Any, variant: str) -> RetrievalMetrics:
    """`search(question, k) -> list[Hit]`; berechnet alle Metriken für eine Variante."""
    r1 = r3 = r5 = 0
    rr = 0.0
    sec5 = 0
    with_distractors = 0
    distractor_hits = 0
    latencies: list[float] = []
    for it in items:
        t0 = time.perf_counter()
        hits: list[Hit] = search(it.question, 10)
        latencies.append((time.perf_counter() - t0) * 1000)
        arts = articles_in_order(hits)
        relevant = set(it.relevant_ids)
        ranks = [i for i, a in enumerate(arts, start=1) if a in relevant]
        first = ranks[0] if ranks else None
        r1 += bool(first and first <= 1)
        r3 += bool(first and first <= 3)
        r5 += bool(first and first <= 5)
        rr += 1.0 / first if first and first <= 10 else 0.0
        if it.source_section:
            sec5 += any(h.chunk.article_id in relevant and h.chunk.section == it.source_section
                        for h in hits[:5])
        if it.distractor_ids:
            with_distractors += 1
            distractor_hits += any(a in it.distractor_ids for a in arts[:5])
    n = len(items)
    latencies.sort()
    return RetrievalMetrics(
        variant=variant, n=n,
        recall_at_1=round(r1 / n, 4), recall_at_3=round(r3 / n, 4), recall_at_5=round(r5 / n, 4),
        mrr_at_10=round(rr / n, 4), section_recall_at_5=round(sec5 / n, 4),
        distractor_at_5=round(distractor_hits / with_distractors, 4) if with_distractors else None,
        latency_ms_p50=round(latencies[n // 2], 1),
    )


def to_markdown(rows: list[RetrievalMetrics], meta: dict[str, Any]) -> str:
    lines = [
        "# Retrieval-Eval",
        "",
        f"Commit `{meta['commit']}` · {meta['timestamp']} · {meta['n']} Fragen · "
        f"Embeddings: `{meta['embed_model'] or '-'}`",
        "",
        "| Variante | R@1 | R@3 | R@5 | MRR@10 | Abschnitt R@5 | Ablenker@5 | p50 ms |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for m in sorted(rows, key=lambda r: (-r.recall_at_5, -r.mrr_at_10)):
        lines.append(
            f"| {m.variant} | {m.recall_at_1:.3f} | {m.recall_at_3:.3f} | {m.recall_at_5:.3f} | "
            f"{m.mrr_at_10:.3f} | {m.section_recall_at_5:.3f} | "
            f"{'-' if m.distractor_at_5 is None else f'{m.distractor_at_5:.2f}'} | "
            f"{m.latency_ms_p50} |")
    lines += ["", "Ablenker@5: Anteil der Fragen mit veraltetem Vorgänger, bei denen dieser unter "
              "den Top-5-Artikeln landet (niedriger ist besser)."]
    return "\n".join(lines) + "\n"


def main() -> int:
    load_dotenv()
    ap = argparse.ArgumentParser(description="Retrieval-Eval")
    ap.add_argument("--profile", default="offline")
    ap.add_argument("--modes", default="bm25,dense,hybrid")
    ap.add_argument("--chunking", default="section,fixed")
    ap.add_argument("--penalties", default="0,1", help="Abwertung veralteter Artikel, 1 = raus")
    ap.add_argument("--no-save", action="store_true")
    args = ap.parse_args()

    items = load_retrieval()
    gw = Gateway(profile=args.profile)
    embed_model = ""
    rows: list[RetrievalMetrics] = []
    for chunking in args.chunking.split(","):
        for mode in args.modes.split(","):
            for pen in (float(p) for p in args.penalties.split(",")):
                r = Retriever.build(mode=mode, chunking=chunking, gateway=gw,
                                    outdated_penalty=pen)
                if r.dense is not None:
                    embed_model = r.dense.model
                variant = f"{mode} · {chunking}" + (" · ohne veraltet" if pen >= 1 else
                                                    f" · Abwertung {pen}" if pen else "")
                m = evaluate(items, r.search, variant)
                rows.append(m)
                print(f"{variant:<40} R@5={m.recall_at_5:.3f} MRR={m.mrr_at_10:.3f}")

    meta = {"commit": _git_commit(), "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
            "n": len(items), "embed_model": embed_model, "profile": args.profile}
    md = to_markdown(rows, meta)
    print("\n" + md)
    if not args.no_save:
        RESULTS.mkdir(parents=True, exist_ok=True)
        stem = f"{meta['timestamp'].replace(':', '').replace('+0000', 'Z')}_retrieval"
        (RESULTS / f"{stem}.json").write_text(json.dumps(
            {"meta": meta, "rows": [asdict(r) for r in rows]}, ensure_ascii=False, indent=2),
            encoding="utf-8")
        (RESULTS / f"{stem}.md").write_text(md, encoding="utf-8")
        print(f"Gespeichert: {RESULTS / (stem + '.md')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
