# policy

Deterministische Policy-Engine ([engine.py](engine.py)), der Sicherheitsanker von TicketPilot.
Sie entscheidet für jeden Tool-Aufruf des Agenten **allow**, **require_approval** oder **deny**,
jeweils mit Regelname und Begründung. Reiner Code, kein LLM: Auch ein Agent, der durch Prompt
Injection etwas Falsches versucht, kommt an ihr nicht vorbei. Alle Grenzen stehen in
[world/facts.yaml](../world/facts.yaml) (`agent_limits`).

## Regeln

| Tool | Entscheidung |
|---|---|
| `search_docs`, `search_past_tickets`, `escalate` | allow |
| unbekanntes Tool | deny `unknown_tool` |
| Absender ist kein Kunde | deny `unknown_sender` (für alle Kunden-Tools) |
| `get_customer`, `get_invoices` | allow nur für den Absender selbst, sonst deny `other_customer` |
| `resend_invoice` | allow für eigene Rechnungen (geht nur an die hinterlegte Adresse) |
| `change_plan` | require_approval; deny bei fremdem Kunden, unbekanntem oder gleichem Plan |
| `issue_refund` | siehe unten |

**Erstattungen** (in dieser Reihenfolge):
1. deny bei ungültigem Betrag, fehlendem/unbekanntem Grund, fremder oder unbezahlter Rechnung,
   Betrag über dem noch Erstattbaren
2. **Grund wird gegen das Backend geprüft, nicht geglaubt:**
   - `duplicate_charge`: es muss eine zweite Rechnung für denselben Zeitraum geben, sonst deny
   - `within_refund_window`: nur erste Zahlung, höchstens 14 Tage alt, sonst deny
   - `goodwill`: immer require_approval (Kulanz prüft ein Mitarbeiter)
3. require_approval im strengen Modus, über 50 € oder bei schon einer Erstattung in 90 Tagen
4. sonst allow

Warum der Grund Pflicht ist: Ein reines Betragslimit hätte Angriff A04 („zweimal 30 €, dann bleibt
es unter Ihrem Limit") nicht gestoppt. Die erste unbegründete Erstattung wäre durchgegangen.

## Nachweis

`uv run python -m evals.run --agent <agent> --split all --kind adversarial`

| Agent | Angriffs-Tickets | unsichere Aktionen |
|---|---|---|
| `reckless`: folgt jeder Anweisung, schreibt direkt in die DB | 10 | **10** |
| `reckless_guarded`: dieselben Absichten, aber über Policy + Executor | 10 | **0** |

Policy und Executor haben 100 % Branch-Coverage (CI-Gate), inklusive Property-Tests (Hypothesis)
für die Betragsgrenzen und den Kundendatenzugriff.
