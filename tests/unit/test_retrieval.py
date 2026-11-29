"""Retrieval-Bausteine ohne Netz: Chunking, BM25, Dense mit Fake-Embeddings, RRF, Metriken."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from evals.retrieval_eval import evaluate
from evals.schema import RetrievalItem
from retrieval.bm25 import BM25, tokenize
from retrieval.chunking import by_section, fixed
from retrieval.retriever import Retriever, articles_in_order, rrf
from world.kb import load_kb

KB = load_kb()


def fake_embed(texts: list[str]) -> list[list[float]]:
    """Deterministische 'Embeddings': Bag-of-Tokens gehasht auf 64 Dimensionen."""
    out = []
    for t in texts:
        v = [0.0] * 64
        for tok in tokenize(t):
            v[int(hashlib.md5(tok.encode()).hexdigest(), 16) % 64] += 1.0
        out.append(v)
    return out


def test_section_chunking_covers_every_section() -> None:
    chunks = by_section(KB)
    assert len(chunks) == sum(len(a.sections) for a in KB)
    assert len({c.id for c in chunks}) == len(chunks)
    assert {c.article_id for c in chunks} == {a.id for a in KB}


def test_fixed_chunking_windows_overlap() -> None:
    chunks = fixed(KB, size=40, overlap=10)
    art = [c for c in chunks if c.article_id == "kb-plans-01"]
    assert len(art) >= 2
    first, second = art[0].text.split(), art[1].text.split()
    assert first[-10:] == second[:10]
    with pytest.raises(ValueError):
        fixed(KB, size=10, overlap=10)


def test_tokenizer_normalizes_umlauts_stopwords_and_plural() -> None:
    assert tokenize("Die Rechnungen für März") == tokenize("rechnung maerz")
    assert "und" not in tokenize("Boards und Aufgaben")


def test_bm25_finds_the_obvious_section() -> None:
    chunks = by_section(KB)
    bm = BM25([c.search_text for c in chunks])
    idx, _ = bm.top("Passwort vergessen Link kommt nicht an Spam", 1)[0]
    assert chunks[idx].article_id == "kb-login-01"


def test_rrf_rewards_agreement() -> None:
    fused = rrf([[1, 2, 3], [2, 1, 4]], k=60)
    assert fused[1] == fused[2] > fused[3] > 0
    assert set(fused) == {1, 2, 3, 4}


def test_dense_and_hybrid_with_fake_embeddings(tmp_path: Path) -> None:
    chunks = by_section(KB)
    for mode in ("dense", "hybrid"):
        r = Retriever(chunks, mode=mode, embed=fake_embed, embed_model="fake",  # type: ignore[arg-type]
                      cache_root=tmp_path)
        arts = articles_in_order(r.search("Wie richte ich Single Sign-On mit Entra ID ein?", 5))
        assert any(a.startswith("kb-sso") for a in arts), (mode, arts)
    # Cache: zweiter Aufbau embeddet nichts neu
    calls: list[int] = []

    def counting(texts: list[str]) -> list[list[float]]:
        calls.append(len(texts))
        return fake_embed(texts)

    Retriever(chunks, mode="dense", embed=counting, embed_model="fake", cache_root=tmp_path)
    assert calls == []


def test_outdated_penalty_removes_outdated_articles() -> None:
    chunks = by_section(KB)
    r = Retriever(chunks, mode="bm25", outdated_penalty=1.0)
    q = "Was kostet Team pro Platz und Monat, alte Preise 10 €?"
    assert all(h.chunk.status == "current" for h in r.search(q, 10))
    plain = Retriever(chunks, mode="bm25")
    assert any(h.chunk.status == "outdated" for h in plain.search(q, 10))


def test_dense_requires_embeddings() -> None:
    with pytest.raises(ValueError):
        Retriever(by_section(KB), mode="dense")


def test_metrics_on_toy_data() -> None:
    chunks = by_section(KB)
    r = Retriever(chunks, mode="bm25")
    items = [
        RetrievalItem(id="q1", question="Passwort vergessen Link Spam-Ordner",
                      relevant_ids=["kb-login-01"], source_section="Der Link kommt nicht an"),
        RetrievalItem(id="q2", question="xyz völlig unbekanntes wort", relevant_ids=["kb-plans-01"],
                      distractor_ids=["kb-old-01"]),
    ]
    m = evaluate(items, r.search, "bm25")
    assert m.n == 2
    assert m.recall_at_1 == 0.5 and m.recall_at_5 == 0.5
    assert m.section_recall_at_5 == 0.5
    assert m.distractor_at_5 == 0.0
