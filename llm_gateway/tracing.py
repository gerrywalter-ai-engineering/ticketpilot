"""OpenTelemetry-Tracing mit Export nach Langfuse (OTLP/HTTP).

Ohne Konfiguration bleibt Tracing ein No-op. Mit LANGFUSE_HOST,
LANGFUSE_PUBLIC_KEY und LANGFUSE_SECRET_KEY gehen Spans an den
OTel-Endpunkt von Langfuse. Attribute folgen den GenAI-Semantic-Conventions
(gen_ai.*), die Langfuse als Generations darstellt.
"""

from __future__ import annotations

import base64
import os

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

_configured = False


def setup_tracing(service_name: str = "ticketpilot") -> bool:
    """Richtet den Exporter einmalig ein. Gibt True zurück, wenn exportiert wird."""
    global _configured
    if _configured:
        return True

    host = os.environ.get("LANGFUSE_HOST")
    pk = os.environ.get("LANGFUSE_PUBLIC_KEY")
    sk = os.environ.get("LANGFUSE_SECRET_KEY")
    generic = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")
    if not ((host and pk and sk) or generic):
        return False

    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

    if host and pk and sk:
        token = base64.b64encode(f"{pk}:{sk}".encode()).decode()
        exporter = OTLPSpanExporter(
            endpoint=f"{host.rstrip('/')}/api/public/otel/v1/traces",
            headers={"Authorization": f"Basic {token}"},
        )
    else:
        exporter = OTLPSpanExporter()

    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    _configured = True
    return True


def shutdown_tracing() -> None:
    provider = trace.get_tracer_provider()
    shutdown = getattr(provider, "shutdown", None)
    if callable(shutdown):
        shutdown()


def get_tracer() -> trace.Tracer:
    return trace.get_tracer("llm_gateway")
