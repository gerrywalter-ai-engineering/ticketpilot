"""Zerlegt die Wissensbasis in Chunks.

Zwei Strategien für den Vergleich in der Retrieval-Eval:
- by_section: ein Chunk pro ##-Abschnitt (Überschrift + Artikeltitel als Kontext)
- fixed: feste Fenster aus N Wörtern mit Überlappung, ohne Rücksicht auf Überschriften
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from world.kb import Article


@dataclass(frozen=True)
class Chunk:
    id: str
    article_id: str
    article_title: str
    section: str
    text: str
    status: str
    updated: date

    @property
    def search_text(self) -> str:
        """Was indiziert wird: Titel und Abschnitt als Kontext, dann der Inhalt."""
        return f"{self.article_title}. {self.section}. {self.text}"


def by_section(articles: tuple[Article, ...] | list[Article]) -> list[Chunk]:
    chunks: list[Chunk] = []
    for a in articles:
        for i, (section, text) in enumerate(a.sections):
            chunks.append(Chunk(
                id=f"{a.id}#s{i}", article_id=a.id, article_title=a.title, section=section,
                text=text, status=a.status, updated=a.updated,
            ))
    return chunks


def fixed(articles: tuple[Article, ...] | list[Article], *, size: int = 80,
          overlap: int = 20) -> list[Chunk]:
    if not 0 <= overlap < size:
        raise ValueError("overlap muss kleiner als size sein")
    chunks: list[Chunk] = []
    for a in articles:
        words = a.body.replace("##", " ").split()
        step = size - overlap
        for n, start in enumerate(range(0, max(len(words) - overlap, 1), step)):
            window = words[start:start + size]
            if not window:
                break
            chunks.append(Chunk(
                id=f"{a.id}#w{n}", article_id=a.id, article_title=a.title, section=f"Fenster {n}",
                text=" ".join(window), status=a.status, updated=a.updated,
            ))
    return chunks


STRATEGIES = {"section": by_section, "fixed": fixed}
