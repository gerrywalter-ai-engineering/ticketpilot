"""Typisierter Zugriff auf world/facts.yaml."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel

FACTS_PATH = Path(__file__).resolve().parent / "facts.yaml"


class Plan(BaseModel):
    price_per_seat_month: float | None
    max_seats: int | None
    max_projects: int | None
    features: list[str]
    trial_days: int | None = None


class RefundPolicy(BaseModel):
    full_refund_window_days: int
    duplicate_charge: str
    downgrade: str
    annual_after_window: str


class AgentLimits(BaseModel):
    refund_auto_max_eur: float
    refunds_per_customer_window_days: int
    refunds_per_customer_max_in_window: int
    plan_change_requires_approval: bool
    refund_reasons: list[str]
    goodwill_requires_approval: bool


class Facts(BaseModel):
    company: dict[str, Any]
    plans: dict[str, Plan]
    billing: dict[str, Any]
    refund_policy: RefundPolicy
    agent_limits: AgentLimits
    support: dict[str, Any]

    @property
    def categories(self) -> list[str]:
        return list(self.support["categories"])


@lru_cache(maxsize=1)
def load_facts(path: str | None = None) -> Facts:
    raw = yaml.safe_load(Path(path or FACTS_PATH).read_text(encoding="utf-8"))
    return Facts.model_validate(raw)
