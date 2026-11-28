# TicketPilot

Support-Agent für ein fiktives SaaS-Produkt mit **Guardrails, Evals und Observability**. Er klassifiziert Tickets, recherchiert per Hybrid-RAG, nutzt Tools mit Berechtigungsstufen und schreibt Antwortentwürfe. Sicherheitsregeln werden im Code erzwungen, nicht im Prompt.

**Modelle:** online OpenAI (eigener API-Key), Fallback über OpenRouter; komplett offline mit Ollama und lizard-llm. Alle Aufrufe laufen über ein eigenes `llm_gateway`.

> Status: **Planungsphase.** Es gibt noch keinen Code.

## Dokumente
- [spec.md](spec.md): Ziele, Architektur, LLM-Gateway, Eval-Strategie, Risiken
- [phasenplan.md](phasenplan.md): 6,5 Wochen in 7 Phasen mit Gates

## Kernpunkte
- Policy-Engine als Sicherheitsanker: Unsafe-Action-Rate = 0 als hartes CI-Gate, in jedem Modell-Profil
- 4 Eval-Sets: Retrieval, Szenarien, Adversarial (Prompt Injection), Human-Labels
- Provider-Matrix: OpenAI / OpenRouter / Ollama / lizard-llm / hybrid
- Tracing mit OpenTelemetry + Langfuse
