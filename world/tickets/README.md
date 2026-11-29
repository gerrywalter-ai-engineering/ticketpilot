# Ticket-Historie

`history.jsonl`: 135 gelöste Support-Tickets mit Antwort, erzeugt mit
[`world/generators/tickets.py`](../generators/tickets.py) auf Kaggle (2x T4, kostenlos) mit
`Qwen2.5-14B-Instruct-AWQ` über vLLM, Profil `kaggle`. 150 Aufrufe, 0 €, ca. 13 Minuten Laufzeit.

Jede Zeile: geplante Merkmale (Kategorie, Kunde aus dem Mock-Backend, Wissensbasis-Artikel,
Ausgang, Tonfall, Sprache, Tippfehler, zweites Anliegen), dazu `subject`, `body` (Kunde) und
`reply` (Support) sowie Herkunft (Prompt-Hash, Zeitpunkt). Der Test
`tests/unit/test_ticket_history.py` prüft die Datei gegen Plan, Welt und Wissensbasis.

| Kategorie | Anzahl |
|---|---|
| feature_question | 27 |
| refund | 26 |
| billing | 25 |
| login_access | 18 |
| other | 18 |
| account_change | 11 |
| bug | 10 |

Ausgang: 97 gelöst, 19 Freigabe, 19 Eskalation. Sprache: 132 Deutsch, 3 Englisch.

## Qualität (Stichprobe 6 Tickets, von Hand geprüft, 2026-11-30)
- Rollen korrekt (Kunde schreibt, Support antwortet): 6/6
- Fakten passen zum jeweiligen Artikel (z. B. 60 Min. Link-Gültigkeit, 30 Tage Korrekturfrist)
- Schwächen: Du und Sie gemischt, eine deutsche Antwort mit englischer Grußformel, eine
  `needs_approval`-Antwort ohne klares „ein Mitarbeiter prüft", geplante Tippfehler fehlen
  teilweise, Tonfall wenig variiert

**Verwendung:** als zweiter Such-Index (frühere ähnliche Fälle), **nicht** als Goldstandard für
Antwortqualität.

## Lücken
- **Englisch:** Alle 15 verworfenen Tickets sollten englisch sein. Das Modell schrieb trotzdem
  Deutsch (vermutlich wegen des deutschen Artikels im Prompt); die Sprachprüfung hat sie
  verworfen. Statt 18 sind nur 3 englische Tickets enthalten. Ein erneuter Lauf mit expliziter
  Sprachanweisung am Ende des Prompts würde die fehlenden IDs nachholen (der Cache überspringt den
  Rest).
