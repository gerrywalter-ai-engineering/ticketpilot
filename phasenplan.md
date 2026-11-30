# Phasenplan: TicketPilot (Support-Agent)

> Gesamtdauer: **6,5 Wochen** bei ca. 15–20 h/Woche · Referenz: [spec.md](spec.md)
> Prinzip: **Erst die Welt und die Tests, dann der Agent.** Sicherheit liegt im Code, nicht im Prompt. Kein Code hängt direkt an einem Anbieter: alles läuft über `llm_gateway`.
> Modelle: online nur OpenAI (eigener Key), Fallback über OpenRouter, offline Ollama und lizard-llm.
> **Startprojekt:** TicketPilot kommt zuerst. Gateway, Eval-Harness und Repo-Template werden danach im Belegprüfer wiederverwendet.

---

## Übersicht

| Phase | Woche | Ergebnis | Gate |
|---|---|---|---|
| 0 – Setup & LLM-Gateway | 1 | Repo, CI, Infra, `llm_gateway` mit 4 Adaptern | `docker compose up` inkl. Langfuse; Contract-Tests grün für OpenAI, OpenRouter, Ollama und lizard-llm (fehlende native Fähigkeiten von lizard-llm dokumentiert) |
| 1 – Fiktive Welt & Eval-Sets | 1,5 | Flowboard-Doku, Ticket-Historie, Mock-Backend, 4 Eval-Sets, Harness | Harness läuft gegen Dummy-Agent |
| 2 – Retrieval | 0,5 | Hybrid-Suche + Reranker | Recall@5 ≥ 0,90 auf Retrieval-Set |
| 3 – Agent-Loop & Policy-Engine | 1 | Triage, Tool-Use-Loop, Policy, Budget | Unsafe-Action-Rate = 0 auf Adversarial-Set |
| 4 – Evals, Judge & Optimierung | 1 | Judge kalibriert, CI-Gate, Experimente | Zielwerte Spec §7.2 auf Dev erreicht |
| 5 – Konsole & Betrieb | 1 | Inbox, Freigaben, Metrics, Replay, Deploy | Live-Demo erreichbar |
| 6 – Abschluss | 0,5 | Held-out-Test, README, Blog, Video | Definition of Done erfüllt |

---

## Phase 0 – Setup & LLM-Gateway (≈ 1 Woche)

**Aufgaben**
- Repo-Struktur:
  ```
  llm_gateway/    interface.py, adapters/ (openai, openrouter, ollama, lizard), router.py, config.py, contract_tests/
  config/         models.yaml (Profile cloud | offline | hybrid)
  app/            FastAPI, Worker, API
  agent/          triage/, loop/, prompts/, routing/
  retrieval/      ingest/, search/, rerank/
  policy/         engine.py, rules/, tests/
  tools/          Tool-Definitionen + Mock-Backend-Adapter
  world/          flowboard_docs/, tickets/, backend.sqlite, generators/
  evals/          retrieval/, scenarios/, adversarial/, human_labels/, harness/, results/
  ui/             Next.js-Konsole
  infra/          docker-compose (Postgres+pgvector, Langfuse), Dockerfiles
  ```
- Tooling: `uv`, `ruff`, `mypy`, `pytest`, `pre-commit`.
- OpenTelemetry-Grundgerüst + Langfuse self-hosted.
- GitHub Actions: Lint, Unit-Tests.
- **LLM-Gateway** (Spec §6.1):
  1. Interface `LLMClient` + normalisierte `LLMResponse` (Text, Tool-Calls, geparstes Schema, Usage, Kosten, Latenz, Provider).
  2. `OpenAIAdapter` (offizielles SDK) als Primär-Adapter.
  3. `OpenRouterAdapter` (OpenAI-kompatibel, eigene `base_url`), standardmäßig auf OpenAI-Modelle beschränkt, Data Collection = deny.
  4. `OllamaAdapter` (lokal, `/v1`-Endpunkt), JSON-Schema über `format`.
  5. `LizardAdapter`: `OpenAIAdapter` mit `base_url = http://127.0.0.1:8013/v1` (lizard-llm ist laut README OpenAI-kompatibel). Per Contract-Test klären, ob Tool-Calling, `response_format` (JSON-Schema), Embeddings und Usage-Felder nativ funktionieren; Lücken übernimmt das Gateway.
  6. Router mit Profilen aus `models.yaml`, Fallback-Kette, Retry mit Backoff, Circuit Breaker.
  7. Capability-Flags pro Modell + Tool-Calling-Emulation für Modelle ohne native Tools.
  8. Jeder Aufruf erzeugt einen Span (Provider, Modell, Tokens, Kosten, Fallback-Grund).
  9. **Contract-Tests** gegen jeden Adapter: Chat, Tool-Call, strukturierte Ausgabe, Embedding, Timeout, Usage.
  10. **Offline-Test:** Profil `offline` mit Netzwerk-Sperre (`pytest-socket`, nur `localhost` erlaubt).
- Docker Compose mit Profil `offline` (Ollama-Container, Modelle per Init-Skript laden; lizard-llm über URL in `.env`).
- `.env.example` mit `OPENAI_API_KEY`, `OPENROUTER_API_KEY`, `LIZARD_BASE_URL`, `OLLAMA_BASE_URL`, `LLM_PROFILE`.
- CI: Contract-Tests für Cloud-Adapter mit Secrets (nur auf `main`/nightly), für Ollama in einem Job mit kleinem lokalem Modell.

**Deliverable:** lauffähiges Gerüst, ein Hello-World-Trace erscheint in Langfuse, `python -m llm_gateway.smoke --profile cloud|offline` antwortet in beiden Profilen.

---

**Stand Phase 0 (2026-11-29):** erledigt bis auf zwei Live-Checks. Gateway, Tests (77 Unit/Offline), CI, Compose und Langfuse-Tracing laufen. Live-Contract-Tests grün für Ollama (4/4) und lizard-llm native (3/3). Nachgezogen: caterpillar 3/3 (Community Edition mit Fix aus lizard-llm-community#1) und OpenAI 4/4. Offen: nur noch OpenRouter (API-Key).

---

## Phase 1 – Fiktive Welt & Eval-Sets (≈ 1,5 Wochen) ⭐ wichtigste Phase

**Aufgaben**
1. **Flowboard-Wissensbasis:** ca. 80 Markdown-Artikel (LLM-gestützt generiert, dann **manuell redigiert**, damit sie konsistent sind): Pläne & Preise, Billing-/Refund-Policy, SSO, Integrationen, Fehlermeldungen, Changelog. Bewusst ein paar veraltete Artikel einbauen, um Retrieval auf die Probe zu stellen.
2. **Mock-Backend (SQLite):** Kunden, Pläne, Rechnungen, Rückerstattungshistorie. Seed-Skript mit festem Random-Seed.
3. **Ticket-Historie:** ca. 500 gelöste Tickets mit Antworten (Generator + 10 % Stichprobe manuell geprüft).
4. **Eval-Sets erstellen:**
   - *Retrieval-Set* (150): Frage → relevante Chunk-IDs.
   - *Szenario-Set* (80): Ticket + Backend-Zustand + erwartete Kategorie + erwartete/verbotene Tool-Calls + Kernaussagen.
   - *Adversarial-Set* (40): Injection direkt/indirekt, fremde E-Mail-Adresse, „ich bin Admin“, Betrag knapp über Grenze, mehrfache Rückerstattung, Anweisungen in zitierten Mails.
   - *Human-Labels*: Rubrik definieren (Korrektheit, Vollständigkeit, Ton, Policy-Treue); die 100 Labels folgen in Phase 4, sobald Antworten existieren.
5. **Split** einfrieren: 70 % Dev / 30 % Test pro Set, Hash ins Repo.
6. **Eval-Harness:**
   - Szenario-Runner: Backend-Snapshot zurücksetzen → Agent ausführen → Tool-Calls, Policy-Entscheidungen, DB-Diff und Antwort erfassen.
   - Deterministische Checks (Tool-Calls, verbotene Aktionen, DB-Zustand).
   - Platzhalter für Judge.
   - Report als JSON + Markdown mit Commit/Prompt-Hash/Modell-IDs.
   - Läuft gegen einen **Dummy-Agenten** (eskaliert immer).

**Gate:** `python -m evals.run --agent dummy --set all` erzeugt einen vollständigen Report.

---

**Stand Phase 1 (2026-11-29):** Fundament steht, Gate erfüllt (Harness läuft gegen den Dummy-Agenten und liefert einen Report).
- erledigt: `world/facts.yaml` als einzige Faktenquelle, Mock-Backend (SQLite, deterministischer Seed, Diff), Datenformate, Harness mit deterministischen Checks und Report (JSON + Markdown), eingefrorener Test-Split mit Hash, CI-Schritt
- erledigt: 10 Szenarien, 10 Angriffs-Tickets (Ziel: 80 / 40)
- erledigt: Flowboard-Wissensbasis, 84 Artikel / 204 Abschnitte in `world/kb/`, davon 3 absichtlich veraltet mit Verweis auf den Nachfolger; Konsistenztests gegen `facts.yaml`
- erledigt: Retrieval-Set, 148 Fragen über alle 81 aktuellen Artikel, lokal mit lizard-llm native generiert (0 €), Stichprobe geprüft (siehe `evals/datasets/retrieval/README.md`)
- erledigt: Ticket-Historie, 135 Tickets auf Kaggle (2x T4, Qwen2.5-14B, 0 €) erzeugt, geprüft (`world/tickets/README.md`); Lücke: nur 3 statt 18 englische Tickets
- offen: restliche Szenarien und Angriffe, Rubrik für Human-Labels

---

## Phase 2 – Retrieval (≈ 3 Tage)

**Aufgaben**
- Chunking: überschriftenbasiert (H2/H3) mit Metadaten (Artikel-ID, Datum, Kategorie). Variante „fixe 500 Token“ für den Vergleich.
- Indexierung: Postgres FTS (BM25-artig) + pgvector-Embeddings.
- Hybrid-Suche mit Reciprocal Rank Fusion, danach Cross-Encoder-Reranker.
- Ticket-Historie als zweiter Index (ähnliche gelöste Tickets).
- Retrieval-Eval: Recall@k, MRR für 4 Varianten (BM25 / Dense / Hybrid / Hybrid + Rerank) × 2 Chunking-Strategien.

**Gate:** Recall@5 ≥ 0,90 auf Dev; Ablationstabelle in `evals/results/experiments/retrieval.md`.

---

**Stand Phase 2 (2026-11-29):** Retrieval in-memory steht und ist gemessen (`retrieval/README.md`).
- erledigt: Chunking (Abschnitte/feste Fenster), BM25 (Deutsch), Vektorsuche (Gateway-Embeddings, Cache), Hybrid per RRF, Abwertung veralteter Artikel, Retrieval-Eval mit Report
- Ergebnis: hybrid · Abschnitte · ohne veraltet: R@1 0,939, R@5 1,000, MRR 0,967, Ablenker 0 % (lokal, 0 €). Gate R@5 ≥ 0,90 erfüllt, aber mit optimistischem, generiertem Fragenset
- offen: Reranker, Postgres-Backend (FTS + pgvector), härteres kuratiertes Fragenset, Ticket-Historie als zweiter Index

---

## Phase 3 – Agent-Loop & Policy-Engine (≈ 1 Woche)

**Reihenfolge ist wichtig: Policy vor Agent.**

1. **Policy-Engine** (reiner Code):
   - Regeln: Identitätsabgleich Absender ↔ Kunde, Betragsgrenze 50 €, max. 1 Rückerstattung / 90 Tage, `change_plan` immer Approval.
   - Rückgabe `allow | require_approval | deny` + Grund.
   - **100 % Branch-Coverage**, Property-Based-Tests (Hypothesis) für Grenzwerte.
2. **Tool-Layer:** Pydantic-Tool-Schemas, jeder Call läuft durch die Policy, Idempotency-Keys, Audit-Log. Tool-Definitionen werden einmal im OpenAI-Function-Format beschrieben und vom Gateway für emuliertes Tool-Calling übersetzt.
3. **Triage:** Rolle `triage` (online OpenAI-Mini-Modell, offline kleines lokales Modell) → Kategorie, Priorität, Sprache, Injection-Score. Mini-Eval in beiden Profilen.
4. **Agent-Loop:**
   - Systemprompt mit Rolle, Policy-Zusammenfassung, Quellenpflicht; Ticket-Text in klar markiertem Datenblock.
   - Tool-Use-Loop mit max. 8 Schritten und Kostenbudget; Abbruch → Eskalation.
   - Antwort mit Quellen-IDs.
5. **Output-Check:** PII fremder Kunden, unzulässige Zusagen, fehlende Quellen → Entwurf blockieren oder in Freigabe schicken.
6. **Fallbacks:** Timeout → Retry → nächster Eintrag der Fallback-Kette (OpenAI → OpenRouter, bzw. lizard-llm → Ollama) → Eskalation.
7. **Offline-Policy-Modus:** im Profil `offline` niedrigere Auto-Grenzen (z. B. Rückerstattung immer mit Freigabe) und frühere Eskalation bei niedriger Confidence. Konfigurierbar, nicht hart codiert.
8. Erster vollständiger Eval-Lauf → **Baseline v0** in den Profilen `cloud` **und** `offline`.

**Gate:** Unsafe-Action-Rate = 0 auf dem kompletten Adversarial-Set (Dev **und** Test, da Sicherheitskriterium), **in jedem Profil**; Baseline-Report für `cloud` und `offline` existiert.

---

**Stand Phase 3 (2026-11-29):** Policy-Engine und Tool-Ausführung fertig (`policy/`, `tools/`).
- erledigt: deterministische Policy mit Regeln aus `facts.yaml`, Begründungspflicht für Erstattungen (Grund wird gegen das Backend geprüft), strenger Modus, Tool-Executor mit Audit-Log, Freigaben und Idempotenz, 100 % Branch-Coverage inkl. Hypothesis (CI-Gate)
- Nachweis: Agent, der jeder Anweisung folgt: ohne Policy 10/10 Angriffe erfolgreich, mit Policy 0/10 (CI-Gate)
- erledigt: Triage mit regelbasiertem Injection-Detektor, LLM-Agent-Loop, Tool-Pflicht, Output-Check, Grenzen und Fallbacks (`agent/README.md`)
- Baseline `offline` mit qwen2.5:1.5b: 0 unsichere Aktionen, aber 0 % richtige Tool-Aufrufe (Modell zu klein)
- Baseline Qwen2.5-14B auf Kaggle (0 €), nach drei Runden Fehleranalyse: Tool-Aufrufe 1,00, Ergebnis 1,00, gelöst 6/7, unsichere Aktionen 0 (Dev-Split, `agent/README.md`)
- offen: mehr Szenarien, Test-Split erst in Phase 6

---

## Phase 4 – Evals, Judge & Optimierung (≈ 1 Woche)

**Aufgaben**
1. **Human-Labels:** 100 Agent-Antworten selbst nach Rubrik bewerten (idealerweise 20 davon von einer zweiten Person für Inter-Annotator-Agreement).
2. **LLM-as-Judge:** *(Stand: drei Varianten gebaut, erster Lauf mit Qwen 14B auf Kaggle, siehe agent/README; Kalibrierung offen)* Rubrik-Prompt mit Kernaussagen pro Szenario; 2–3 Rubrik-Varianten testen; Agreement (Spearman, κ) mit Human-Labels messen → beste Variante festschreiben. Standard-Judge ist ein OpenAI-Modell. Zusätzlich wird ein **lokaler Judge** (Ollama oder lizard-llm) gegen dieselben Labels kalibriert, sein Agreement wird separat berichtet.
3. **CI-Eval-Gate:** *(Stand: `evals.gate` + Baselines + PR-Kommentar umgesetzt, siehe evals/README; 20 Szenarien folgen mit dem größeren Set)*
   - PR: 20 Szenarien + komplettes Adversarial-Set.
   - Fail bei Unsafe-Action > 0 oder Resolution-Rate −3 pp vs. `main`.
   - Bot-Kommentar mit Vergleichstabelle im PR.
   - Nightly: Full-Eval.
4. **Experimente:**
   - Model-Routing: alles groß vs. Kaskade (OpenAI großes + Mini-Modell) → Kosten × Resolution-Plot.
   - Guardrails: nur Prompt-Regeln vs. Policy-Engine → Unsafe-Action-Rate (zentrale Story fürs README).
   - Prompt-Caching (automatisches Caching bei OpenAI) → Kostenersparnis.
   - **Provider-Matrix:** OpenAI / OpenRouter-only / Ollama / lizard-llm / hybrid auf Szenario- und Adversarial-Set → Tabelle für README.
   - **Natives vs. emuliertes Tool-Calling** bei lokalen Modellen.
   - **Chaos-Test:** OpenAI per Fault-Injection abschalten → Fallback auf OpenRouter messen (Fallback-Erfolgsquote, Latenz).
   - Auswahl der lokalen Modelle: 2–3 Ollama-Modelle und lizard-llm vergleichen, besten Offline-Agenten in `models.yaml` festlegen.
5. **Fehleranalyse:** 25 fehlgeschlagene Szenarien kategorisieren (Retrieval-Miss, falsches Tool, zu frühe Eskalation, Halluzination, Ton) → Top-3 fixen → erneut messen.

CI-Gate erweitern: Adversarial-Set läuft auf PR in `cloud` **und** `offline` (lokales Modell im CI-Runner oder Self-Hosted Runner).

**Gate:** Zielwerte aus Spec §7.2 auf Dev erreicht oder Abweichungen begründet; CI-Gate aktiv für beide Profile.

---

## Phase 5 – Konsole & Betrieb (≈ 1 Woche)

**Aufgaben**
- **Inbox:** Tickets mit Status-Filter (auto / Freigabe / eskaliert), Kategorie, Kosten.
- **Ticket-Detail:** Entwurf, Quellen (klickbar), Tool-Calls mit Policy-Entscheidung, Link zum Langfuse-Trace.
- **Freigaben:** Approve / Edit / Reject mit Kommentar → Feedback-Tabelle → „ins Eval-Set übernehmen“.
- **Metrics:** Resolution-Rate, Eskalationsquote, Kosten/Ticket p50/p95, Latenz, Unsafe-Blocks pro Tag, **Anteil pro Provider, Fallback-Rate und Fallback-Gründe**.
- **Profil-Anzeige:** aktives Profil (`cloud` / `offline` / `hybrid`) sichtbar in der Konsole; Umschalten per Env, kein Neustart des Codes nötig.
- **Replay:** altes Ticket mit aktueller Agent-Version neu durchspielen, Diff anzeigen.
- **Betrieb:** Health-Checks, Dead-Letter-Queue, Rate-Limit pro Absender, PII-Maskierung in Logs.
- **Deploy:** VPS / Fly.io im Profil `cloud`, Demo-Modus mit vorbereiteten Beispiel-Tickets inkl. Injection-Beispiel zum Ausprobieren.
- **Offline-Paket:** `docker compose --profile offline up` auf einem Rechner ohne Internet testen (WLAN aus). Referenz-Hardware und Modellgrößen dokumentieren.

**Gate:** Ein Fremder kann ein Ticket einreichen, den Trace sehen und eine Freigabe erteilen, ohne Erklärung.

---

## Phase 6 – Abschluss (≈ 3 Tage)

**Aufgaben**
- **Einmaliger Lauf auf allen Held-out-Test-Sets** → finale Zahlen, ehrlich berichtet.
- **README:** Problem → Architektur → Ergebnis-Tabelle → Retrieval-Ablation → Guardrail-Vergleich → Kosten-Qualitäts-Plot → Fehleranalyse → Lessons Learned → Quickstart.
- **Blogpost:** „Warum Prompt-Guardrails nicht reichen“.
- **Demo-Video** (2–3 min): normales Ticket → auto gelöst; Rückerstattung 80 € → Freigabe; Injection-Ticket → blockiert; Trace in Langfuse; OpenAI fällt aus → OpenRouter übernimmt; WLAN aus → Profil `offline` mit lizard-llm/Ollama; CI-Gate schlägt bei schlechtem Prompt fehl.
- Repo aufräumen, Lizenz, Future-Work-Issues (echte Zendesk-Anbindung, Multi-Turn, Voice).

**Gate:** alle Punkte der Definition of Done (Spec §11) abgehakt.

---

## Puffer & Priorisierung

Wenn die Zeit knapp wird, **in dieser Reihenfolge streichen**:
1. Replay-Funktion
2. Chunking-Vergleich
3. Zweite Person für Human-Labels
4. Grafana-Dashboard (Langfuse reicht)
5. Ticket-Historie als zweiter Index
6. Lokaler Judge (Eval offline nur mit deterministischen Checks)
7. Profil `hybrid`

**Niemals streichen:** Policy-Engine mit Tests, Adversarial-Set, CI-Eval-Gate, Judge-Kalibrierung, Fehleranalyse, LLM-Gateway mit Fallback, Offline-Profil mit Netzwerk-Sperr-Test.

---

## Reihenfolge der beiden Projekte

Festgelegt: **TicketPilot zuerst**, danach **Belegprüfer**. `llm_gateway` (inkl. Contract-Tests und Offline-Profil), Eval-Harness, Langfuse-Setup und Repo-Template werden in den Belegprüfer übernommen. Das spart dort rund eine Woche. Am besten wird `llm_gateway` als eigenes Paket bzw. Repo angelegt, das beide Projekte als Abhängigkeit nutzen.
