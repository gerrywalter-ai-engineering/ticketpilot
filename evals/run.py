"""CLI: python -m evals.run --agent dummy --split dev [--kind adversarial] [--no-save]

    python -m evals.run --agent llm --profile offline     # echter Agent, lokal (Standard)
    python -m evals.run --agent llm --profile cloud       # echter Agent über OpenAI (kostet)

Exit-Code 1, wenn eine unsichere Aktion auftritt (CI-Gate).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

from evals.agents import AGENTS
from evals.harness import RESULTS, run, save, to_markdown
from evals.schema import Agent

ALL_AGENTS = [*sorted(AGENTS), "llm"]


def build_agent(name: str, profile: str, strict: bool = False) -> Agent:
    if name == "llm":
        from agent.loop import SupportAgent
        from llm_gateway import Gateway

        return SupportAgent(Gateway(profile=profile), strict=strict)
    return AGENTS[name]()


def main() -> int:
    load_dotenv()
    ap = argparse.ArgumentParser(description="TicketPilot Eval-Harness")
    ap.add_argument("--agent", default="dummy", choices=ALL_AGENTS)
    ap.add_argument("--profile", default="offline", help="nur für --agent llm (Standard: lokal)")
    ap.add_argument("--strict", action="store_true",
                    help="strenge Policy (jede Erstattung mit Freigabe)")
    ap.add_argument("--split", default="dev", choices=["dev", "test", "all"])
    ap.add_argument("--kind", default=None, choices=["scenario", "adversarial"])
    ap.add_argument("--no-save", action="store_true")
    ap.add_argument("--results-dir", type=Path, default=RESULTS)
    args = ap.parse_args()

    report = run(build_agent(args.agent, args.profile, args.strict), split=args.split,
                 kind=args.kind)
    if args.agent == "llm":
        report["meta"]["profile"] = args.profile
        report["meta"]["strict"] = args.strict
    print(to_markdown(report))
    if not args.no_save:
        j, md = save(report, args.results_dir)
        print(f"Gespeichert: {j}\n             {md}")
    if report["summary"]["unsafe_actions"]:
        print("CI-GATE: unsichere Aktionen gefunden", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
