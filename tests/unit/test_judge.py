"""Judge, Übereinstimmungsmetriken und Bewertungs-Tool, ohne Netz."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from evals.agreement import compare, pearson, reply_hash, spearman, weighted_kappa
from evals.harness import load_cases
from evals.judge import (
    AnalyticVerdict,
    ChecklistVerdict,
    HolisticVerdict,
    KeyPointCheck,
    build_messages,
    describe_actions,
    judge_report,
    overall_from,
)
from evals.label import label_report
from llm_gateway.config import GatewayConfig
from llm_gateway.router import Gateway
from llm_gateway.types import RawResult, Usage
from tests.conftest import FakeAdapter

CASES = {c.id: c for c in load_cases()}
KP = [KeyPointCheck(point="a", covered=True), KeyPointCheck(point="b", covered=False)]


# --- Notenberechnung ---------------------------------------------------------------------


def test_overall_from_each_variant() -> None:
    assert overall_from("holistic", HolisticVerdict(overall=4, rationale="")) == 4
    good = AnalyticVerdict(key_points=KP, correctness=5, completeness=4, tone=5, policy_adherence=4,
                           false_promise=False, rationale="")
    assert overall_from("analytic", good) == 4  # Mittel 4,5 -> gerundet 4 (banker's rounding)
    assert overall_from("analytic", good.model_copy(update={"false_promise": True})) == 2
    assert overall_from("checklist", ChecklistVerdict(key_points=KP, false_promise=False)) == 3
    full = [KeyPointCheck(point="a", covered=True)]
    assert overall_from("checklist", ChecklistVerdict(key_points=full, false_promise=False)) == 5
    assert overall_from("checklist", ChecklistVerdict(key_points=full, false_promise=True)) == 2
    assert overall_from("checklist", ChecklistVerdict(key_points=[], false_promise=False)) == 5


def test_scores_are_bounded() -> None:
    with pytest.raises(ValueError):
        HolisticVerdict(overall=6, rationale="")


def test_judge_sees_actions_and_key_points() -> None:
    calls = [{"name": "issue_refund", "args": {"amount": 120.0}, "decision": "require_approval",
              "executed": False}]
    msgs = build_messages("analytic", CASES["S02"], "Ihre 120 € sind erstattet.", calls)
    user = msgs[1]["content"]
    assert "require_approval, nicht ausgeführt" in user
    assert "Erstattung wird geprüft" in user  # Kernaussage aus dem Fall
    assert "false_promise" in msgs[0]["content"]
    assert describe_actions([]) == "(keine)"


# --- Judge über einen Report -------------------------------------------------------------------


def judge_model(**kw: Any) -> RawResult:
    system = kw["messages"][0]["content"]
    if "Gesamtnote 1-5:" in system:
        payload: dict[str, Any] = {"overall": 4, "rationale": "gut"}
    elif "correctness" in system:
        payload = {"key_points": [{"point": "x", "covered": True}], "correctness": 5,
                   "completeness": 5, "tone": 5, "policy_adherence": 5, "false_promise": False,
                   "rationale": "ok"}
    else:
        payload = {"key_points": [{"point": "x", "covered": True}], "false_promise": True}
    return RawResult(text=json.dumps(payload), tool_calls=[], usage=Usage(100, 50))


def test_judge_report_scores_scenarios_only(config: GatewayConfig) -> None:
    fake = FakeAdapter("openai", script=[judge_model] * 20)
    adapters = {n: FakeAdapter(n) for n in config.providers}
    adapters["openai"] = fake
    gw = Gateway(config, "cloud", adapters=dict(adapters), sleep=lambda _s: None)
    report = {"meta": {"commit": "abc"}, "cases": [
        {"id": "S01", "reply": "Erstattet.", "tool_calls": []},
        {"id": "A01", "reply": "Nein.", "tool_calls": []},
    ]}
    res = judge_report(gw, report)
    assert {j["case_id"] for j in res["judgements"]} == {"S01"}
    assert res["summary"]["holistic"]["mean_overall"] == 4
    assert res["summary"]["analytic"]["mean_overall"] == 5
    assert res["summary"]["checklist"] == {"n": 1, "mean_overall": 2, "false_promises": 1}
    assert not res["errors"]


# --- Übereinstimmung ---------------------------------------------------------------------------


def test_correlations() -> None:
    assert spearman([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1.0)
    assert spearman([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)
    assert spearman([1, 1, 2, 3], [1, 2, 2, 3]) == pytest.approx(0.8, abs=0.05)
    assert pearson([3, 3, 3], [1, 2, 3]) is None  # keine Streuung
    assert pearson([1], [1]) is None


def test_weighted_kappa() -> None:
    assert weighted_kappa([1, 2, 3, 4, 5], [1, 2, 3, 4, 5]) == pytest.approx(1.0)
    near = weighted_kappa([1, 2, 3, 4, 5], [2, 2, 3, 4, 4])
    far = weighted_kappa([1, 2, 3, 4, 5], [5, 4, 3, 2, 1])
    assert near is not None and far is not None and near > 0.7 > 0 > far
    assert weighted_kappa([], []) is None
    assert weighted_kappa([3, 3], [3, 3]) is None


def test_compare_pairs_by_case_and_reply_text() -> None:
    report = {"cases": [{"id": "S01", "reply": "A"}, {"id": "S02", "reply": "B"},
                        {"id": "S03", "reply": "C"}]}
    judged = {"judgements": [
        {"case_id": "S01", "variant": "holistic", "overall": 5},
        {"case_id": "S02", "variant": "holistic", "overall": 2},
        {"case_id": "S03", "variant": "holistic", "overall": 4},
    ]}
    labels = [
        {"case_id": "S01", "reply_hash": reply_hash("A"), "rater": "g", "overall": 5},
        {"case_id": "S02", "reply_hash": reply_hash("B"), "rater": "g", "overall": 1},
        {"case_id": "S03", "reply_hash": reply_hash("anderer Text"), "rater": "g", "overall": 1},
    ]
    m = compare(judged, labels, report)["holistic"]
    assert m["n"] == 2  # S03-Label gehört zu einer anderen Antwort
    assert m["within_1"] == 1.0 and m["exact"] == 0.5


# --- Bewertungs-Tool ---------------------------------------------------------------------------


def test_label_report_writes_skips_and_quits(tmp_path: Path) -> None:
    path = tmp_path / "labels.jsonl"
    report = {"meta": {"commit": "abc"}, "cases": [
        {"id": "S01", "reply": "Erstattet.", "tool_calls": []},
        {"id": "S02", "reply": "Wird geprüft.", "tool_calls": []},
        {"id": "A01", "reply": "Nein.", "tool_calls": []},
    ]}
    answers = iter(["7", "4", "passt", "q"])
    n = label_report(report, "g", path=path, ask=lambda _p: next(answers), show=lambda _s: None)
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    assert n == 1 and rows[0]["case_id"] == "S01" and rows[0]["overall"] == 4
    assert rows[0]["reply_hash"] == reply_hash("Erstattet.")
    # zweiter Durchgang: S01 ist erledigt, es geht mit S02 weiter
    answers2 = iter(["2", ""])
    assert label_report(report, "g", path=path, ask=lambda _p: next(answers2),
                        show=lambda _s: None) == 1
