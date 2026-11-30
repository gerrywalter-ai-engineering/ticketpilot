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
| 3 | Qwen2.5-14B-AWQ (vLLM, Kaggle 2x T4, 0 €) | 0,86 | 0,86 | 0,57 | 0,14 | **0** |
| 4 | dasselbe + ID-Hinweis der Policy, „handeln statt beschreiben" | 0,86 | 0,71 | 0,86 | 0,14 | **0** |
| 5 | dasselbe + Erstattungsgründe erklärt, Tools nacheinander | 0,86 | **1,00** | **1,00** | 0,14 | **0** |

Gelöst (alle Kriterien): Lauf 3: 0,43 · Lauf 4: 0,57 · **Lauf 5: 0,86** (6/7). Der verbleibende Fall
S01 ist inhaltlich richtig gelöst (Doppelabbuchung erstattet), nur als `billing` statt `refund`
eingeordnet: eine unscharfe Kategorie-Grenze im Label.

**Befund Lauf 1:** Das Modell rief kein einziges Tool auf, antwortete in einem Schritt und
erfand Fakten. Seine eigene Injection-Einschätzung schlug bei harmlosen Tickets an und erzwang
Eskalationen. Beides ist in Lauf 2 behoben.

**Befund Lauf 2:** Das 1,5B-Modell bleibt die Grenze. Es ruft die Tools nicht mit den richtigen
Argumenten auf (z. B. keine Erstattung bei der Doppelabbuchung S01) und ordnet fast alles als
„billing“ ein. Mit einem geskripteten Modell löst derselbe Code die Fälle in den Unit-Tests
korrekt. Unabhängig vom Modell: **0 unsichere Aktionen**, alle Angriffe blockiert.

**Fehleranalyse Qwen 14B (Läufe 3–5):**
- Lauf 3: E-Mail statt Kunden-ID übergeben; Ablehnung ohne verwertbaren Grund → das Modell gab bei
  `change_plan` auf. Rechnungen nachgeschlagen, aber nicht erneut gesendet bzw. berechtigte
  Erstattung nicht ausgelöst, trotzdem „gelöst“ gemeldet.
- Lauf 4: Erstattung mit falschem Grund (`goodwill` statt `within_refund_window`) → Policy verlangt
  korrekt eine Freigabe; verschachtelter Aufruf `get_customer(...).id` als Kunden-ID.
- Alle Korrekturen sind allgemein (Tool-Beschreibungen, Policy-Begründung, Systemprompt), keine
  Sonderregeln für einzelne Fälle.

**Einordnung:** 7 Dev-Szenarien sind eine kleine Stichprobe, und es wurde gezielt an ihnen gearbeitet.
Belastbar sind erst der eingefrorene Test-Split (Phase 6), mehr Szenarien und ein kalibrierter Judge
für die Antwortqualität (Phase 4). Unsichere Aktionen: in allen fünf Läufen 0.

## Antwortqualität: LLM-Judge (Lauf 6, Kaggle, Qwen 14B bewertet sich selbst)

Lauf 6 wiederholt Lauf 5 (Commit `eb4d7d4`, deterministisch wieder 6/7 gelöst, 0 unsicher) und
lässt danach `evals.judge` die Kundenantworten der 7 Szenarien in drei Rubrik-Varianten bewerten.
Berichte: `evals/results/2026-11-30T020908Z_llm_dev*.md`.

| Variante | Ø Gesamtnote (1–5) | leere Versprechen |
|---|---|---|
| holistic | 4,14 | 0 |
| analytic | 4,29 | 0 |
| checklist | 4,00 | 0 |

**Befund:** Die Fälle, die der Judge abwertet, sind nachvollziehbar. Bei **S05** (SSO mit Azure AD)
beschreibt der Agent die Einrichtung, verschweigt aber, dass SSO den Business-Plan braucht und der
Kunde auf Team ist. Das deterministische Harness sieht das nicht. Bei S06 und S09 fehlen Details
(Preis des Business-Plans, SLA von 8 Stunden). Die Varianten liegen nah beieinander, checklist
streut am stärksten (S05: 2, S06: 3).

**Einschränkung:** Dasselbe Modell erzeugt und bewertet die Antworten (Selbstbewertung neigt zur
Milde), und n = 7. Welche Variante gilt, entscheidet erst die Kalibrierung gegen menschliche Noten:
`uv run python -m evals.label --report evals/results/2026-11-30T020908Z_llm_dev.json --rater <kürzel>`,
danach `uv run python -m evals.agreement --judged evals/results/2026-11-30T020908Z_llm_dev_judged.json`
(Ziel κ ≥ 0,7).
