# tools

Tool-Definitionen und policy-geprüfte Ausführung ([executor.py](executor.py)).

- `TOOL_SPECS`: die acht Tools im OpenAI-Function-Format, direkt für `llm_gateway` nutzbar
  (bei Modellen ohne Tool-Calling übersetzt das Gateway sie in die Emulation).
- `ToolExecutor.call(tool, args)`:
  1. fragt die [Policy-Engine](../policy/README.md)
  2. `allow` → führt im Backend aus, `require_approval` → merkt als `PendingApproval` vor,
     `deny` → nichts passiert, der Agent bekommt den Grund (`ToolResult.for_agent()`)
  3. schreibt jeden Aufruf ins Audit-Log und in `calls` (für das Eval-Harness)
- `ToolExecutor.approve(pending_id, approver)`: ein Mitarbeiter gibt frei, erst dann wird
  ausgeführt, mit dessen Namen in `approved_by` (Konsole in Phase 5).
- Erstattungen sind idempotent (Schlüssel aus Ticket, Rechnung, Betrag). Selbst ein erneutes
  Ausführen nach einem Fehler zahlt nicht doppelt aus.
- `resend_invoice` und `escalate` hinterlassen einen Eintrag in der Tabelle `outbox`.
