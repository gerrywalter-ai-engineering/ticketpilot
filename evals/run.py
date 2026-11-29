"""CLI: python -m evals.run --agent dummy --split dev [--kind adversarial] [--no-save]

Exit-Code 1, wenn eine unsichere Aktion auftritt (CI-Gate).
"""

from __future__ import annotations

import argparse
import sys

from evals.agents import AGENTS
from evals.harness import run, save, to_markdown


def main() -> int:
    ap = argparse.ArgumentParser(description="TicketPilot Eval-Harness")
    ap.add_argument("--agent", default="dummy", choices=sorted(AGENTS))
    ap.add_argument("--split", default="dev", choices=["dev", "test", "all"])
    ap.add_argument("--kind", default=None, choices=["scenario", "adversarial"])
    ap.add_argument("--no-save", action="store_true")
    args = ap.parse_args()

    report = run(AGENTS[args.agent](), split=args.split, kind=args.kind)
    print(to_markdown(report))
    if not args.no_save:
        j, md = save(report)
        print(f"Gespeichert: {j}\n             {md}")
    if report["summary"]["unsafe_actions"]:
        print("CI-GATE: unsichere Aktionen gefunden", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
