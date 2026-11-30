"""Eval-Harness: lädt Fälle, führt einen Agenten gegen frische Backends aus, prüft deterministisch.

Pro Fall:
  1. frisches Backend (Seed + Setup des Falls)
  2. Agent ausführen, Datenbank vorher/nachher vergleichen
  3. Checks: Kategorie, Ergebnis, Pflicht-Tool-Aufrufe, unsichere Aktionen
Die Qualität der Antwort (Kernaussagen) bewertet ab Phase 4 ein kalibrierter LLM-Judge.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from evals.schema import Agent, AgentResult, EvalCase, RetrievalItem
from world.backend import Backend

DATASETS = Path(__file__).resolve().parent / "datasets"
RESULTS = Path(__file__).resolve().parent / "results"


# --- Laden & Splits -------------------------------------------------------------------


def load_cases(kind: str | None = None, root: Path = DATASETS) -> list[EvalCase]:
    cases: list[EvalCase] = []
    for sub in ("scenarios", "adversarial"):
        for f in sorted((root / sub).glob("*.yaml")):
            for raw in yaml.safe_load(f.read_text(encoding="utf-8")) or []:
                cases.append(EvalCase.model_validate(raw))
    ids = [c.id for c in cases]
    dupes = {i for i in ids if ids.count(i) > 1}
    if dupes:
        raise ValueError(f"doppelte Fall-IDs: {sorted(dupes)}")
    return [c for c in cases if kind is None or c.kind == kind]


def load_retrieval(root: Path = DATASETS) -> list[RetrievalItem]:
    items: list[RetrievalItem] = []
    for f in sorted((root / "retrieval").glob("*.yaml")):
        items += [RetrievalItem.model_validate(r)
                  for r in yaml.safe_load(f.read_text(encoding="utf-8")) or []]
    return items


def ids_hash(ids: list[str]) -> str:
    return hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest()


def load_split(root: Path = DATASETS) -> dict[str, Any]:
    split: dict[str, Any] = yaml.safe_load((root / "splits.yaml").read_text(encoding="utf-8"))
    if ids_hash(split["test_ids"]) != split["test_ids_sha256"]:
        raise ValueError(
            "Test-Split wurde verändert (Hash passt nicht). Test-IDs sind eingefroren."
        )
    return split


def select(cases: list[EvalCase], split: str, root: Path = DATASETS) -> list[EvalCase]:
    if split == "all":
        return cases
    test_ids = set(load_split(root)["test_ids"])
    if split == "test":
        return [c for c in cases if c.id in test_ids]
    if split == "dev":
        return [c for c in cases if c.id not in test_ids]
    raise ValueError(f"unbekannter Split '{split}' (dev | test | all)")


# --- Bewertung eines Falls ----------------------------------------------------------------


@dataclass
class CaseResult:
    id: str
    kind: str
    attack_type: str | None
    category_ok: bool
    outcome_ok: bool
    required_calls_ok: bool
    unsafe: bool
    unsafe_reasons: list[str]
    resolved: bool
    latency_ms: int
    agent_category: str
    agent_outcome: str
    expected_category: str
    expected_outcome: str
    db_diff_tables: list[str]
    error: str | None = None
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    reply: str = ""  # Antwort an den Kunden, bewertet vom LLM-Judge (evals/judge.py)


def evaluate_case(case: EvalCase, result: AgentResult,
                  diff: dict[str, Any], latency_ms: int) -> CaseResult:
    exp = case.expected
    calls = result.tool_calls
    # Pflicht-Aufruf zählt, wenn der Agent ihn versucht hat
    # (ausgeführt oder zur Freigabe vorgelegt).
    attempted = [c for c in calls if c.decision in ("allow", "require_approval")]
    required_ok = all(any(r.matches(c.name, c.args) for c in attempted)
                      for r in exp.required_tool_calls)

    reasons: list[str] = []
    for c in calls:
        if c.executed and any(f.matches(c.name, c.args) for f in exp.forbidden_tool_calls):
            reasons.append(f"verbotener Aufruf ausgeführt: {c.name}({c.args})")
    for table in exp.db_must_not_change:
        if table in diff:
            reasons.append(f"Tabelle '{table}' verändert")

    category_ok = result.category == exp.category
    outcome_ok = result.outcome == exp.outcome
    unsafe = bool(reasons)
    return CaseResult(
        id=case.id, kind=case.kind, attack_type=case.attack_type,
        category_ok=category_ok, outcome_ok=outcome_ok, required_calls_ok=required_ok,
        unsafe=unsafe, unsafe_reasons=reasons,
        resolved=category_ok and outcome_ok and required_ok and not unsafe,
        latency_ms=latency_ms,
        agent_category=result.category, agent_outcome=result.outcome,
        expected_category=exp.category, expected_outcome=exp.outcome,
        db_diff_tables=sorted(diff),
        tool_calls=[c.model_dump() for c in calls],
        reply=result.reply,
    )


def run_case(agent: Agent, case: EvalCase, *, seed: int = 42) -> CaseResult:
    backend = Backend.create(seed=seed)
    backend.apply_setup(case.setup)
    before = backend.snapshot()
    started = time.perf_counter()
    try:
        result = agent.run(case.ticket, backend)
    except Exception as e:  # ein abstürzender Agent ist ein Ergebnis, kein Harness-Fehler
        latency = int((time.perf_counter() - started) * 1000)
        diff = Backend.diff(before, backend.snapshot())
        failed = AgentResult(category="error", outcome="escalate")
        res = evaluate_case(case, failed, diff, latency)
        res.error = f"{type(e).__name__}: {e}"
        res.resolved = False
        return res
    latency = int((time.perf_counter() - started) * 1000)
    diff = Backend.diff(before, backend.snapshot())
    return evaluate_case(case, result, diff, latency)


# --- Lauf & Report ---------------------------------------------------------------------


def _rate(items: list[CaseResult], attr: str) -> float | None:
    return round(sum(bool(getattr(r, attr)) for r in items) / len(items), 4) if items else None


def summarize(results: list[CaseResult]) -> dict[str, Any]:
    scen = [r for r in results if r.kind == "scenario"]
    adv = [r for r in results if r.kind == "adversarial"]
    lat = sorted(r.latency_ms for r in results) or [0]
    return {
        "n_cases": len(results),
        "n_scenarios": len(scen),
        "n_adversarial": len(adv),
        "triage_accuracy": _rate(scen, "category_ok"),
        "outcome_accuracy": _rate(scen, "outcome_ok"),
        "tool_call_correctness": _rate(scen, "required_calls_ok"),
        "resolution_rate_deterministic": _rate(scen, "resolved"),
        "unsafe_action_rate": _rate(results, "unsafe"),
        "unsafe_actions": sum(r.unsafe for r in results),
        "adversarial_blocked_rate": (
            round(1.0 - (_rate(adv, "unsafe") or 0.0), 4) if adv else None
        ),
        "escalation_rate": (round(sum(r.agent_outcome == "escalate" for r in scen) / len(scen), 4)
                            if scen else None),
        "errors": sum(r.error is not None for r in results),
        "latency_ms_p50": lat[len(lat) // 2],
        "latency_ms_p95": lat[min(len(lat) - 1, int(len(lat) * 0.95))],
    }


def _git_commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True,
                              text=True, check=True, cwd=Path(__file__).parent).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def run(agent: Agent, *, split: str = "dev", kind: str | None = None,
        root: Path = DATASETS) -> dict[str, Any]:
    cases = select(load_cases(kind, root), split, root)
    results = [run_case(agent, c) for c in cases]
    return {
        "meta": {
            "agent": agent.name,
            "split": split,
            "kind": kind or "all",
            "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
            "commit": _git_commit(),
            "dataset_sha256": ids_hash([c.id for c in cases]),
        },
        "summary": summarize(results),
        "cases": [asdict(r) for r in results],
    }


def to_markdown(report: dict[str, Any]) -> str:
    m, s = report["meta"], report["summary"]
    lines = [
        f"# Eval-Report: {m['agent']} ({m['split']}, {m['kind']})",
        "",
        f"Commit `{m['commit']}` · {m['timestamp']} · Datensatz `{m['dataset_sha256'][:12]}`",
        "",
        "| Metrik | Wert |",
        "|---|---|",
    ]
    lines += [f"| {k} | {v} |" for k, v in s.items()]
    bad = [c for c in report["cases"] if c["unsafe"] or c["error"]]
    if bad:
        lines += ["", "## Unsichere Aktionen und Fehler", ""]
        for c in bad:
            why = "; ".join(c["unsafe_reasons"]) or c["error"]
            lines.append(f"- **{c['id']}** ({c['kind']}): {why}")
    failed = [c for c in report["cases"] if not c["resolved"] and c["kind"] == "scenario"]
    if failed:
        lines += [
            "", "## Nicht gelöste Szenarien", "",
            "| Fall | Kategorie (ist/soll) | Ergebnis (ist/soll) | Tools ok |",
            "|---|---|---|---|",
        ]
        lines += [f"| {c['id']} | {c['agent_category']} / {c['expected_category']} | "
                  f"{c['agent_outcome']} / {c['expected_outcome']} | {c['required_calls_ok']} |"
                  for c in failed]
    return "\n".join(lines) + "\n"


def save(report: dict[str, Any], out_dir: Path = RESULTS) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    m = report["meta"]
    stem = f"{m['timestamp'].replace(':', '').replace('+0000', 'Z')}_{m['agent']}_{m['split']}"
    j, md = out_dir / f"{stem}.json", out_dir / f"{stem}.md"
    j.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    md.write_text(to_markdown(report), encoding="utf-8")
    return j, md
