"""Retriever: BM25, dicht oder hybrid (RRF), optional mit Abwertung veralteter Artikel.

    r = Retriever.build(mode="hybrid", chunking="section", gateway=Gateway(profile="offline"))
    hits = r.search("Wie bekomme ich mein Geld zurück?", k=5)
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from llm_gateway import Gateway
from retrieval.bm25 import BM25
from retrieval.chunking import STRATEGIES, Chunk
from retrieval.dense import CACHE_DIR, DenseIndex, EmbedFn
from world.kb import load_kb

Mode = Literal["bm25", "dense", "hybrid"]


@dataclass(frozen=True)
class Hit:
    chunk: Chunk
    score: float


def rrf(rankings: list[list[int]], *, k: int = 60) -> dict[int, float]:
    """Reciprocal Rank Fusion: Summe von 1/(k + Rang) über alle Rankings (Rang ab 1)."""
    fused: dict[int, float] = {}
    for ranking in rankings:
        for rank, idx in enumerate(ranking, start=1):
            fused[idx] = fused.get(idx, 0.0) + 1.0 / (k + rank)
    return fused


class Retriever:
    def __init__(self, chunks: list[Chunk], *, mode: Mode = "hybrid",
                 embed: EmbedFn | None = None, embed_model: str = "",
                 outdated_penalty: float = 0.0, candidates: int = 50, rrf_k: int = 60,
                 cache_root: Path = CACHE_DIR):
        if mode != "bm25" and embed is None:
            raise ValueError(f"Modus '{mode}' braucht eine Embedding-Funktion")
        if not 0.0 <= outdated_penalty <= 1.0:
            raise ValueError("outdated_penalty muss zwischen 0 und 1 liegen")
        self.chunks, self.mode = chunks, mode
        self.outdated_penalty, self.candidates, self.rrf_k = outdated_penalty, candidates, rrf_k
        texts = [c.search_text for c in chunks]
        self.bm25 = BM25(texts) if mode in ("bm25", "hybrid") else None
        self.dense = (DenseIndex(texts, embed, model=embed_model, cache_root=cache_root)
                      if mode in ("dense", "hybrid") and embed is not None else None)

    @classmethod
    def build(cls, *, mode: Mode = "hybrid", chunking: str = "section",
              gateway: Gateway | None = None, include_outdated: bool = True,
              outdated_penalty: float = 0.0, cache_root: Path = CACHE_DIR) -> Retriever:
        articles = [a for a in load_kb() if include_outdated or a.status == "current"]
        chunks = STRATEGIES[chunking](articles)
        embed: Callable[[list[str]], list[list[float]]] | None = None
        model = ""
        if mode != "bm25":
            gw = gateway or Gateway()
            model = gw.chain("embedding")[0].resolved_model()
            embed = lambda texts: gw.embed(texts).vectors  # noqa: E731
        return cls(chunks, mode=mode, embed=embed, embed_model=model,
                   outdated_penalty=outdated_penalty, cache_root=cache_root)

    def search(self, query: str, k: int = 5) -> list[Hit]:
        n = self.candidates
        if self.mode == "bm25":
            assert self.bm25 is not None
            scored = dict(self.bm25.top(query, n))
        elif self.mode == "dense":
            assert self.dense is not None
            scored = dict(self.dense.top(query, n))
        else:
            assert self.bm25 is not None and self.dense is not None
            scored = rrf([[i for i, _ in self.bm25.top(query, n)],
                          [i for i, _ in self.dense.top(query, n)]], k=self.rrf_k)
        if self.outdated_penalty:
            scored = {i: s * (1.0 - self.outdated_penalty)
                      if self.chunks[i].status == "outdated" else s for i, s in scored.items()}
        ranked = sorted(scored.items(), key=lambda x: x[1], reverse=True)
        return [Hit(self.chunks[i], s) for i, s in ranked if s > 0][:k]


def articles_in_order(hits: list[Hit]) -> list[str]:
    """Artikel-IDs in Trefferreihenfolge, jede nur einmal (für Metriken auf Artikelebene)."""
    return list(dict.fromkeys(h.chunk.article_id for h in hits))
