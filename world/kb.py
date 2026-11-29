"""Flowboard-Wissensbasis: Laden und Prüfen der Hilfe-Artikel.

Format: Markdown-Dateien in world/kb/, je Datei mehrere Artikel. Jeder Artikel beginnt
mit einem YAML-Frontmatter-Block:

    ---
    id: kb-billing-03
    title: Rechnung erneut anfordern
    category: billing
    updated: 2026-10-02
    status: current            # current | outdated
    plans: [team, business]    # optional, für wen der Artikel gilt
    superseded_by: kb-...      # nur bei status: outdated
    ---
    Fließtext mit ## Abschnitten

Veraltete Artikel sind absichtlich enthalten: Das Retrieval (Phase 2) muss den
aktuellen Stand bevorzugen, und die Eval misst das.
"""

from __future__ import annotations

import re
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

KB_DIR = Path(__file__).resolve().parent / "kb"

_BLOCK = re.compile(r"^---\n(?P<meta>id:.*?)\n---\n", re.MULTILINE | re.DOTALL)


class Article(BaseModel):
    id: str
    title: str
    category: str
    updated: date
    status: Literal["current", "outdated"] = "current"
    plans: list[str] = Field(default_factory=list)
    superseded_by: str | None = None
    body: str
    source_file: str

    @property
    def sections(self) -> list[tuple[str, str]]:
        """(Überschrift, Text) je ##-Abschnitt; Text vor dem ersten ## heißt 'Überblick'."""
        parts = re.split(r"^## +(.+)$", self.body, flags=re.MULTILINE)
        out: list[tuple[str, str]] = []
        if parts[0].strip():
            out.append(("Überblick", parts[0].strip()))
        for i in range(1, len(parts), 2):
            out.append((parts[i].strip(), parts[i + 1].strip()))
        return out


def parse_file(path: Path) -> list[Article]:
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    matches = list(_BLOCK.finditer(text))
    articles: list[Article] = []
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        meta = yaml.safe_load(m.group("meta"))
        body = text[m.end():end].strip()
        articles.append(Article(**meta, body=body, source_file=path.name))
    return articles


@lru_cache(maxsize=1)
def load_kb(root: str | None = None) -> tuple[Article, ...]:
    base = Path(root) if root else KB_DIR
    articles = [a for f in sorted(base.glob("*.md")) for a in parse_file(f)]
    ids = [a.id for a in articles]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        raise ValueError(f"doppelte Artikel-IDs: {dupes}")
    return tuple(articles)


def by_id() -> dict[str, Article]:
    return {a.id: a for a in load_kb()}
