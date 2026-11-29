"""Vektorsuche: Embeddings über llm_gateway, Kosinus-Ähnlichkeit mit numpy, Cache auf Platte."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path

import numpy as np

CACHE_DIR = Path(__file__).resolve().parent / ".cache"

EmbedFn = Callable[[list[str]], list[list[float]]]


def prefixes_for(model: str) -> tuple[str, str]:
    """Manche Embedding-Modelle erwarten Präfixe für Dokumente bzw. Anfragen."""
    if "nomic" in model:
        return "search_document: ", "search_query: "
    if "e5" in model:
        return "passage: ", "query: "
    return "", ""


class EmbeddingCache:
    """Speichert Vektoren je Modell als jsonl (Schlüssel: sha256 des Textes)."""

    def __init__(self, model: str, root: Path = CACHE_DIR):
        safe = "".join(c if c.isalnum() or c in "-._" else "_" for c in model)
        self.path = root / f"embeddings-{safe}.jsonl"
        self.vectors: dict[str, list[float]] = {}
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                row = json.loads(line)
                self.vectors[row["h"]] = row["v"]

    @staticmethod
    def key(text: str) -> str:
        return hashlib.sha256(text.encode()).hexdigest()

    def get_or_embed(self, texts: list[str], embed: EmbedFn, batch: int = 32) -> np.ndarray:
        missing = [t for t in dict.fromkeys(texts) if self.key(t) not in self.vectors]
        if missing:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                for i in range(0, len(missing), batch):
                    part = missing[i:i + batch]
                    for text, vec in zip(part, embed(part), strict=True):
                        self.vectors[self.key(text)] = vec
                        f.write(json.dumps({"h": self.key(text), "v": vec}) + "\n")
        return np.array([self.vectors[self.key(t)] for t in texts], dtype=np.float32)


def normalize_rows(m: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    result: np.ndarray = m / norms
    return result


class DenseIndex:
    def __init__(self, docs: list[str], embed: EmbedFn, *, model: str,
                 cache_root: Path = CACHE_DIR):
        self.embed, self.model = embed, model
        self.doc_prefix, self.query_prefix = prefixes_for(model)
        self.cache = EmbeddingCache(model, cache_root)
        self.matrix = normalize_rows(
            self.cache.get_or_embed([self.doc_prefix + d for d in docs], embed))

    def scores(self, query: str) -> np.ndarray:
        q = normalize_rows(self.cache.get_or_embed([self.query_prefix + query], self.embed))[0]
        result: np.ndarray = self.matrix @ q
        return result

    def top(self, query: str, k: int) -> list[tuple[int, float]]:
        s = self.scores(query)
        idx = np.argsort(-s)[:k]
        return [(int(i), float(s[i])) for i in idx]
