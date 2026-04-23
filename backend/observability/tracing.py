"""OpenTelemetry tracing for the CascadeIQ backend.

Spans are exported over OTLP/HTTP when OTEL_EXPORTER_OTLP_ENDPOINT is set
(for example http://jaeger:4318). Without an endpoint spans are still created
so trace ids can be attached to incidents, but nothing is exported.
"""
from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from typing import Iterator

from opentelemetry import propagate, trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

logger = logging.getLogger(__name__)

SERVICE_NAME = os.getenv("OTEL_SERVICE_NAME", "cascadeiq-backend")
_configured = False


def configure_tracing(app=None) -> bool:
    """Install the tracer provider once and instrument the FastAPI app."""
    global _configured
    if os.getenv("OTEL_SDK_DISABLED", "false").lower() == "true":
        return False
    if not _configured:
        provider = TracerProvider(resource=Resource.create({
            "service.name": SERVICE_NAME,
            "deployment.environment": os.getenv("DEPLOY_ENVIRONMENT", "local"),
        }))
        if os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

            provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
            logger.info("Exporting traces to %s", os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"])
        trace.set_tracer_provider(provider)
        _configured = True
    if app is not None:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        FastAPIInstrumentor.instrument_app(app, excluded_urls="metrics,health")
    return True


def get_tracer():
    if not _configured:
        configure_tracing()
    return trace.get_tracer("cascadeiq")


@contextmanager
def span(name: str, **attributes) -> Iterator[trace.Span]:
    with get_tracer().start_as_current_span(name) as current:
        for key, value in attributes.items():
            if value is not None:
                current.set_attribute(key, value if isinstance(value, (str, int, float, bool)) else str(value))
        yield current


def current_trace_id() -> str | None:
    context = trace.get_current_span().get_span_context()
    if not context.is_valid:
        return None
    return format(context.trace_id, "032x")


def inject_headers(headers: dict | None = None) -> dict:
    """Return headers carrying the active trace context for outbound calls."""
    carrier = dict(headers or {})
    propagate.inject(carrier)
    return carrier
