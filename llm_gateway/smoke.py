"""Smoke-Test und Erreichbarkeits-Check.

    python -m llm_gateway.smoke --check
    python -m llm_gateway.smoke --profile offline --role triage
    python -m llm_gateway.smoke --profile cloud --role agent --prompt "Sag hallo"
"""

from __future__ import annotations

import argparse
import sys

import httpx2
from dotenv import load_dotenv

from llm_gateway.config import load_config
from llm_gateway.errors import AllProvidersFailed
from llm_gateway.router import Gateway
from llm_gateway.tracing import setup_tracing, shutdown_tracing


def check_providers() -> int:
    cfg = load_config()
    print(f"{'Provider':<20} {'Netz':<6} {'Status':<18} URL")
    for name, p in cfg.providers.items():
        url = p.resolved_base_url()
        key = p.resolved_api_key()
        if p.network == "cloud" and not key:
            status = "kein API-Key"
        else:
            try:
                r = httpx2.get(
                    f"{url.rstrip('/')}/models",
                    headers={"Authorization": f"Bearer {key}"},
                    timeout=3,
                )
                status = "erreichbar" if r.status_code == 200 else f"HTTP {r.status_code}"
            except httpx2.HTTPError:
                status = "nicht erreichbar"
        print(f"{name:<20} {p.network:<6} {status:<18} {url}")
    return 0


def run_smoke(profile: str, role: str, prompt: str) -> int:
    exporting = setup_tracing()
    gw = Gateway(profile=profile)
    try:
        resp = gw.chat(role, [{"role": "user", "content": prompt}], max_tokens=200)
    except AllProvidersFailed as e:
        print(f"FEHLER: {e}", file=sys.stderr)
        return 1
    finally:
        if exporting:
            shutdown_tracing()
    print(f"Profil:   {profile} / Rolle: {role}")
    print(f"Modell:   {resp.model_key} ({resp.provider}: {resp.model})")
    print(f"Latenz:   {resp.latency_ms} ms   Tokens: {resp.usage.input_tokens}/"
          f"{resp.usage.output_tokens}   Kosten: ${resp.cost_usd:.6f}")
    if resp.fell_back:
        print("Fallback: " + " -> ".join(f"{a.model_key}[{a.outcome}:{a.reason}]"
                                        for a in resp.attempts))
    print(f"Tracing:  {'an Langfuse/OTLP' if exporting else 'aus'}")
    print(f"Antwort:  {resp.text}")
    return 0


def main() -> int:
    load_dotenv()
    ap = argparse.ArgumentParser(description="LLM-Gateway Smoke-Test")
    ap.add_argument("--check", action="store_true", help="Erreichbarkeit aller Provider prüfen")
    ap.add_argument("--profile", default=None, help="cloud | offline | hybrid")
    ap.add_argument("--role", default="triage")
    ap.add_argument("--prompt", default="Antworte mit genau einem Wort: Hallo")
    args = ap.parse_args()
    if args.check:
        return check_providers()
    import os

    return run_smoke(args.profile or os.environ.get("LLM_PROFILE", "cloud"), args.role, args.prompt)


if __name__ == "__main__":
    raise SystemExit(main())
