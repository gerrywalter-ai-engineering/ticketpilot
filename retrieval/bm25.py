"""BM25 (Okapi) für deutsche Hilfetexte, ohne externe Abhängigkeiten.

Tokenisierung bewusst einfach: Kleinschreibung, Wörter aus Buchstaben/Ziffern,
deutsche Stoppwörter raus, Umlaute vereinheitlicht und ein sehr leichtes Suffix-
Stemming (Plural/Flexion), damit "Rechnungen" auch "Rechnung" findet.
"""

from __future__ import annotations

import math
import re
from collections import Counter

_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


def _fold(text: str) -> str:
    return text.lower().translate(_UMLAUTS)


_STOPWORD_TEXT = """
aber alle als also am an auch auf aus bei bin bis bitte da damit dann das dass dem den der des
die dies diese diesem diesen dieser doch du durch ein eine einem einen einer eines er es für
gibt hab habe haben hat ich ihr ihre im in ist ja kann kein keine man mein meine meinem meinen
mich mir mit muss nach nicht noch nur ob oder sich sie sind so über um und uns unser unsere vom
von vor wann war warum was weil wenn wer werden wie wieder will wir wird wo zu zum zur
"""
# In derselben Schreibweise wie die Tokens (Umlaute aufgelöst), sonst rutscht "für" durch.
STOPWORDS = frozenset(_fold(w) for w in _STOPWORD_TEXT.split())

_TOKEN = re.compile(r"[a-z0-9]+")
_SUFFIXES = ("ungen", "ung", "en", "er", "es", "e", "n", "s")


def stem(word: str) -> str:
    for suf in _SUFFIXES:
        if word.endswith(suf) and len(word) - len(suf) >= 4:
            return word[: -len(suf)]
    return word


def tokenize(text: str) -> list[str]:
    return [stem(t) for t in _TOKEN.findall(_fold(text)) if t not in STOPWORDS and len(t) > 1]


class BM25:
    def __init__(self, docs: list[str], *, k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.docs = [tokenize(d) for d in docs]
        self.tf = [Counter(d) for d in self.docs]
        self.lengths = [len(d) for d in self.docs]
        self.avgdl = sum(self.lengths) / max(len(self.docs), 1)
        df: Counter[str] = Counter()
        for d in self.docs:
            df.update(set(d))
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def scores(self, query: str) -> list[float]:
        q = tokenize(query)
        out = []
        for tf, length in zip(self.tf, self.lengths, strict=True):
            s = 0.0
            for t in q:
                f = tf.get(t, 0)
                if f:
                    denom = f + self.k1 * (1 - self.b + self.b * length / self.avgdl)
                    s += self.idf.get(t, 0.0) * f * (self.k1 + 1) / denom
            out.append(s)
        return out

    def top(self, query: str, k: int) -> list[tuple[int, float]]:
        s = self.scores(query)
        ranked = sorted(range(len(s)), key=lambda i: s[i], reverse=True)
        return [(i, s[i]) for i in ranked[:k] if s[i] > 0]
