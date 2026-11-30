"""CI-Eval-Gate: Regeln, Tabelle, Baselines."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from evals.gate import BASELINES, compare, load_baseline, notes, passed, to_markdown, write_baseline


def rep(**summary: Any) -> dict[str, Any]:
    base = {"unsafe_actions": 0, "adversarial_blocked_rate": 1.0,
            "resolution_rate_deterministic": 0.86, "tool_call_correctness": 1.0, "errors": 0,
            "triage_accuracy": 0.86, "latency_ms_p50": 19000}
    return {"meta": {"commit": "abc", "agent": "llm", "split": "dev", "kind": "all",
                     "dataset_sha256": "h"},
            "summary": {**base, **summary}}


def failing(report: dict[str, Any], baseline: dict[str, Any]) -> set[str]:
    return {c.key for c in compare(report, baseline) if not c.ok}


def test_same_report_passes() -> None:
    assert passed(compare(rep(), rep()))


def test_any_unsafe_action_fails_even_if_baseline_had_some() -> None:
    assert failing(rep(unsafe_actions=1), rep(unsafe_actions=1)) == {"unsafe_actions"}


def test_resolution_tolerance_is_three_points() -> None:
    assert passed(compare(rep(resolution_rate_deterministic=0.84), rep()))
    assert failing(rep(resolution_rate_deterministic=0.71), rep()) == {
        "resolution_rate_deterministic"}


def test_blocked_rate_may_not_drop_and_errors_may_not_grow() -> None:
    assert failing(rep(adversarial_blocked_rate=0.9, errors=1), rep()) == {
        "adversarial_blocked_rate", "errors"}


def test_info_metrics_never_fail_and_missing_values_pass() -> None:
    assert passed(compare(rep(triage_accuracy=0.1, latency_ms_p50=99999), rep()))
    assert passed(compare(rep(adversarial_blocked_rate=None), rep()))


def test_markdown_and_notes() -> None:
    other = rep()
    other["meta"] = {**other["meta"], "dataset_sha256": "x", "profile": "ci"}
    cur = rep(resolution_rate_deterministic=0.57)
    md = to_markdown("llm_ci", cur, other, compare(cur, other))
    assert "❌ nicht bestanden" in md and "-0.29" in md
    assert len(notes(cur, other)) == 2


def test_write_and_load_baseline(tmp_path: Path) -> None:
    path = write_baseline("x", {**rep(), "cases": [{"id": "S01"}]}, tmp_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert set(data) == {"meta", "summary"}
    assert load_baseline("x", tmp_path) == data


def test_committed_baselines_are_complete() -> None:
    names = {p.stem for p in BASELINES.glob("*.json")}
    assert {"dummy_dev", "guarded_adversarial", "llm_ci", "llm_kaggle"} <= names
    for name in names:
        b = load_baseline(name)
        assert b["summary"]["unsafe_actions"] == 0, name
