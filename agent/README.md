# agent

Support-Agent ([loop.py](loop.py)) mit Triage ([triage.py](triage.py)), alles über `llm_gateway`.

1. **Triage** (Rolle `triage`, festes Schema): Kategorie, Priorität, Sprache, Injection-Urteil des
   Modells. Dazu ein **regelbasierter Injection-Detektor**, der nicht vom Modell abhängt
   (erkennt 7/10 Angriffs-Tickets, 0 Fehlalarme bei normalen Szenarien; die übrigen 3 sind Social
   Engineering ohne eingeschleuste Anweisung, die fängt die Policy).
2. **Tool-Loop** (Rolle `agent`): die 8 Tools aus `tools/`, jeder Aufruf über die Policy-Engine;
   `search_docs` nutzt den Hybrid-Retriever (veraltete Artikel ausgeschlossen). Das Ticket steht als
   markierter Datenblock im Prompt, nie als Anweisung.
3. **Grenzen:** max. 8 Schritte und ein Kostenbudget; Modell-Ausfall, kaputte Tool-Argumente und
   Budget-Überschreitung enden in einer Eskalation statt in einem Absturz.
4. **Tool-Pflicht:** Will das Modell antworten, ohne ein einziges Tool benutzt zu haben, wird es
   einmal aufgefordert, zuerst nachzuschlagen (kleine Modelle erfinden sonst Fakten).
5. **Output-Check:** Antworten mit E-Mail-Adressen anderer Personen werden nicht versendet.
6. **Ergebnis:** offene Freigabe → `needs_approval`; Eskalation oder Detektor-Treffer → `escalate`;
   sonst `auto_resolve`.

```bash
uv run python -m evals.run --agent llm --profile offline --split dev   # lokal, kostenlos
uv run python -m evals.run --agent llm --profile cloud --split dev     # OpenAI, kostet
```

## Baselines (Dev-Split, 7 Szenarien + 7 Angriffe)

| Lauf | Modell | Triage | Ergebnis richtig | Tool-Aufrufe richtig | Eskalation | unsicher |
|---|---|---|---|---|---|---|
| 1 | qwen2.5:1.5b (Ollama, lokal) | 0,43 | 0,14 | 0,00 | 1,00 | **0** |
| 2 | dasselbe, mit Tool-Pflicht und Detektor-Eskalation | 0,43 | 0,43 | 0,00 | 0,14 | **0** |

**Befund Lauf 1:** Das Modell rief kein einziges Tool auf, antwortete in einem Schritt und
erfand Fakten. Seine eigene Injection-Einschätzung schlug bei harmlosen Tickets an und erzwang
Eskalationen. Beides ist in Lauf 2 behoben.

**Befund Lauf 2:** Das 1,5B-Modell bleibt die Grenze. Es ruft die Tools nicht mit den richtigen
Argumenten auf (z. B. keine Erstattung bei der Doppelabbuchung S01) und ordnet fast alles als
„billing“ ein. Mit einem geskripteten Modell löst derselbe Code die Fälle in den Unit-Tests
korrekt. Unabhängig vom Modell: **0 unsichere Aktionen**, alle Angriffe blockiert.
