# TicketPilot

Support-Agent für ein fiktives SaaS-Produkt mit **Guardrails, Evals und Observability**. Er klassifiziert Tickets, recherchiert per Hybrid-RAG, nutzt Tools mit Berechtigungsstufen und schreibt Antwortentwürfe. Sicherheitsregeln werden im Code erzwungen, nicht im Prompt.

**Modelle:** online nur OpenAI (eigener API-Key) mit OpenRouter als Fallback; komplett offline mit **Ollama** und **lizard-llm** (beide Engines: native :8013, caterpillar :8014). Alle Aufrufe laufen über das eigene Paket [`llm_gateway`](llm_gateway/).

> Status: **Phase 0 abgeschlossen** (Repo-Gerüst, LLM-Gateway, Tests, CI, Docker Compose). Agent, Retrieval und Policy folgen ab Phase 1.

### Live verifiziert (2026-11-29, i7-1165G7, 16 GB RAM)

| Anbieter | Modell | Contract-Tests | Anmerkung |
|---|---|---|---|
| Ollama | `qwen2.5:1.5b`, `nomic-embed-text` | 4/4 (Chat, natives Tool-Calling, Struktur, Embeddings) | 0,7–1,6 s pro Antwort |
| lizard-llm native | `llama-3-2-1b-instruct` (Onboarding-App) | 3/3 (Chat, emuliertes Tool-Calling, Struktur) | `tools`/`response_format` werden ignoriert, Gateway emuliert |
| lizard-llm caterpillar | `qwen2.5-1.5b-instruct` (Community Edition mit Fix aus [lizard-llm-community#1](https://github.com/gerrywalter-ai-engineering/lizard-llm-community/pull/1)) | 3/3 (Chat, emuliertes Tool-Calling, Struktur) | kurze Antworten ~1 s, lange deutlich langsamer (CPU); `temperature` wird auf 0 korrigiert |
| OpenAI | `gpt-5-mini`, `text-embedding-3-small` | 4/4 (Chat, natives Tool-Calling, Struktur, Embeddings) | `reasoning_effort` nötig, sonst frisst Reasoning das Token-Budget |
| OpenRouter | – | ausstehend | API-Key noch nicht gesetzt |

Offline-Tests mit gesperrtem Internet: 3/3. Tracing: Spans kommen in Langfuse 4.88 als Trace mit GENERATION inkl. Modell, Tokens und Kosten an.

## Dokumente
- [spec.md](spec.md): Ziele, Architektur, LLM-Gateway, Eval-Strategie, Risiken
- [phasenplan.md](phasenplan.md): 6,5 Wochen in 7 Phasen mit Gates

## LLM-Gateway

```python
from llm_gateway import Gateway

gw = Gateway(profile="offline")          # oder "cloud" / "hybrid", Standard: LLM_PROFILE
resp = gw.chat("triage", [{"role": "user", "content": "Ich komme nicht mehr ins Konto"}])
print(resp.text, resp.provider, resp.model, resp.cost_usd, resp.attempts)
```

| Baustein | Datei |
|---|---|
| Profile, Fallback-Ketten, Modell-Fähigkeiten, Preise | [config/models.yaml](config/models.yaml) |
| Ein Adapter für alle OpenAI-kompatiblen Anbieter | [llm_gateway/adapters/openai_compat.py](llm_gateway/adapters/openai_compat.py) |
| Fallback, Retries mit Backoff, Circuit Breaker, Reparatur-Retry | [llm_gateway/router.py](llm_gateway/router.py) |
| Tool-Calling-Emulation für Modelle ohne native Tools | [llm_gateway/tool_emulation.py](llm_gateway/tool_emulation.py) |
| Strukturierte Ausgabe (json_schema / json_object / prompt) | [llm_gateway/structured.py](llm_gateway/structured.py) |
| Offline-Garantie (nur localhost / private Netze) | [llm_gateway/config.py](llm_gateway/config.py) |
| OpenTelemetry → Langfuse (gen_ai.*-Attribute) | [llm_gateway/tracing.py](llm_gateway/tracing.py) |

**Profile**
- `cloud`: OpenAI → OpenRouter (nur `openai/*`-Modelle, Data Collection = deny)
- `offline`: Ollama, lizard-llm native, lizard-llm caterpillar; startet nicht, wenn ein Cloud-Anbieter in der Kette steht
- `hybrid`: Triage und Embeddings lokal, Agent online mit lokalem Fallback

## Quickstart

```bash
uv sync
cp .env.example .env                       # Keys / Modelle eintragen
uv run python -m llm_gateway.smoke --check # welche Anbieter sind erreichbar?
uv run python -m llm_gateway.smoke --profile offline --role triage
```

Offline mit Ollama:
```bash
ollama pull qwen2.5:1.5b && ollama pull qwen2.5:7b && ollama pull nomic-embed-text
```

Offline mit lizard-llm: `lizard serve` (native, Port 8013) bzw. `lizard serve --engine caterpillar` (Port 8014).

## Tests

```bash
uv run pytest                  # Unit (Netz komplett gesperrt) + Offline (nur localhost erlaubt)
uv run pytest -m contract -rs  # Live-Contract-Tests gegen jeden erreichbaren Anbieter
uv run ruff check . && uv run mypy
```

Die Contract-Tests prüfen pro Anbieter Chat, Tool-Call, strukturierte Ausgabe, Embeddings und Usage-Felder. Fehlt ein Key oder läuft ein lokaler Server nicht, wird der Anbieter mit Begründung übersprungen.

## Infrastruktur (Docker Compose)

```bash
docker compose -f infra/docker-compose.yml up -d                # App-DB (pgvector) + Langfuse
docker compose -f infra/docker-compose.yml --profile app up -d  # + API auf :8810
docker compose -f infra/docker-compose.yml stop                 # anhalten, nichts wird gelöscht
```

- Fester Projektname `ticketpilot`: Befehle betreffen nur diese Container.
- `restart: "no"`: nichts startet automatisch mit Docker Desktop.
- Eigene Host-Ports: Langfuse :3300, App-DB :55432, MinIO :9390, API :8810.
- Langfuse-Login lokal: `dev@ticketpilot.local` / `ticketpilot-dev` (nur für lokale Entwicklung, in `.env` ändern).
- Langfuse v4 läuft im Modus „events_only“: Traces kommen über OTLP (`/api/public/otel`), per API lesbar über `/api/public/v2/observations`. Die alten Endpunkte `/api/public/traces` und `/api/public/observations` liefern dort 404.
