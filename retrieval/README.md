# retrieval

Suche über die Flowboard-Wissensbasis (`world/kb/`).

| Baustein | Datei |
|---|---|
| Chunking nach `##`-Abschnitten oder in festen Wortfenstern | [chunking.py](chunking.py) |
| BM25 für Deutsch (Umlaute, Stoppwörter, leichtes Stemming), ohne Abhängigkeiten | [bm25.py](bm25.py) |
| Vektorsuche über `llm_gateway`-Embeddings, Cache auf Platte | [dense.py](dense.py) |
| Retriever: BM25, dicht oder hybrid per Reciprocal Rank Fusion, Abwertung veralteter Artikel | [retriever.py](retriever.py) |

```python
from llm_gateway import Gateway
from retrieval.retriever import Retriever

r = Retriever.build(mode="hybrid", chunking="section", gateway=Gateway(profile="offline"),
                    outdated_penalty=1.0)   # veraltete Artikel raus
for hit in r.search("Wie bekomme ich mein Geld zurück?", k=5):
    print(hit.chunk.article_id, hit.chunk.section, round(hit.score, 4))
```

## Ergebnisse (2026-11-29, `uv run python -m evals.retrieval_eval`)

148 Fragen, lokal mit `nomic-embed-text` über Ollama, 0 € Kosten.

| Variante | R@1 | R@3 | R@5 | MRR@10 | Abschnitt R@5 | Ablenker@5 |
|---|---|---|---|---|---|---|
| **hybrid · Abschnitte · ohne veraltet** | **0,939** | **0,993** | **1,000** | **0,967** | 0,932 | **0,00** |
| hybrid · Abschnitte | 0,939 | 0,993 | 1,000 | 0,966 | 0,932 | 0,50 |
| BM25 · feste Fenster | 0,919 | 0,987 | 0,993 | 0,951 | – | 0,67 |
| BM25 · Abschnitte | 0,905 | 0,980 | 0,993 | 0,944 | 0,953 | 0,50 |
| hybrid · feste Fenster | 0,878 | 0,953 | 0,980 | 0,922 | – | 0,67 |
| dicht · Abschnitte | 0,831 | 0,939 | 0,960 | 0,892 | 0,878 | 0,33 |
| dicht · feste Fenster | 0,777 | 0,872 | 0,926 | 0,833 | – | 0,33 |

Abschnitt R@5 ist bei festen Fenstern nicht definiert. Ablenker@5 = Anteil der 6 Fragen mit
veraltetem Vorgänger, bei denen dieser unter den Top 5 landet.

**Entscheidung:** Standard ist **hybrid mit Abschnitts-Chunking, veraltete Artikel ausgeschlossen**
(`outdated_penalty=1.0`). Gleiche Trefferquote, aber kein Risiko, dass der Agent mit alten Preisen
oder der alten 30-Tage-Frist antwortet.

**Einschränkungen**
- Die Fragen sind generiert und übernehmen oft Wörter aus den Artikeln. Das bevorzugt BM25 und macht
  alle Werte zu optimistisch. Ein härteres, von Hand formuliertes Set steht noch aus.
- Die gemessene Latenz nutzt gecachte Embeddings; eine neue Anfrage braucht für die Einbettung
  zusätzlich ca. 185 ms (Ollama, CPU).
- Reranker (Cross-Encoder) und Postgres-Speicher (FTS + pgvector) folgen.
