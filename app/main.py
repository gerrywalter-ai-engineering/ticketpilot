"""TicketPilot-API (Phase 0: Health und Gateway-Ping)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from llm_gateway import AllProvidersFailed, Gateway, setup_tracing
from llm_gateway.tracing import shutdown_tracing

load_dotenv()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    app.state.tracing = setup_tracing("ticketpilot-api")
    app.state.gateway = Gateway()
    yield
    if app.state.tracing:
        shutdown_tracing()


app = FastAPI(title="TicketPilot", version="0.1.0", lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, Any]:
    gw: Gateway = app.state.gateway
    return {
        "status": "ok",
        "profile": gw.profile_name,
        "offline": gw.profile.offline,
        "tracing": app.state.tracing,
        "roles": {role: list(chain) for role, chain in gw.profile.roles.items()},
    }


class PingRequest(BaseModel):
    role: str = "triage"
    prompt: str = "Antworte mit genau einem Wort: Hallo"


@app.post("/llm/ping")
def llm_ping(req: PingRequest) -> dict[str, Any]:
    gw: Gateway = app.state.gateway
    try:
        resp = gw.chat(req.role, [{"role": "user", "content": req.prompt}], max_tokens=200)
    except AllProvidersFailed as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    return {
        "text": resp.text,
        "model_key": resp.model_key,
        "provider": resp.provider,
        "latency_ms": resp.latency_ms,
        "cost_usd": resp.cost_usd,
        "attempts": [a.__dict__ for a in resp.attempts],
    }
