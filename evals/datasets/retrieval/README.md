# Retrieval-Set

`generated.yaml`: 148 Kundenfragen, je eine pro Abschnitt eines aktuellen Wissensbasis-Artikels
(bis zu 2 pro Artikel, alle 81 aktuellen Artikel abgedeckt). Erzeugt mit
`world/generators/retrieval.py`, lokal über lizard-llm native (`qwen2.5-1.5b-instruct`,
Q4_K_M), 0 € Kosten, ca. 40 Minuten.

## Felder
- `relevant_ids`: der Artikel, aus dem die Frage erzeugt wurde
- `source_section`: der Abschnitt, aus dem sie erzeugt wurde
- `distractor_ids`: veraltete Vorgänger, die nicht gefunden werden sollten

## Qualität (Stichprobe 20 Fragen, von Hand geprüft, 2026-11-29)
- Artikel korrekt: 20/20, damit ist **Recall@k auf Artikelebene die Hauptmetrik**
- Abschnitt korrekt: ca. 17/20, Abschnitts-Recall nur als Nebenmetrik
- Formulierung: etwa die Hälfte übernimmt Wörter des Artikels fast 1:1. Das bevorzugt
  Stichwortsuche (BM25) und macht die Werte eher **zu optimistisch**.
- ca. 4/20 schwach formuliert oder leicht missverstanden

## Nächster Schritt
Ein kleineres, von Hand nachgebessertes Set (`curated.yaml`) mit freieren
Formulierungen und Fragen, die mehrere Artikel brauchen, als härterer Vergleich.
