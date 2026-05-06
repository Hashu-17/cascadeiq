"""payment-service: payment API that depends on auth-service, with fault injection."""
import asyncio
import os
import random
import time

import httpx
from typing import Literal

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Gauge, Histogram, generate_latest
from pydantic import BaseModel, Field

SERVICE_NAME = os.getenv("SERVICE_NAME", "payment-service")
PORT = int(os.getenv("PORT", "9001"))
AUTH_SERVICE_URL = os.getenv("AUTH_SERVICE_URL", "http://auth-service:9002")

REGISTRY = CollectorRegistry()
REQUESTS = Counter("demo_requests_total", "Requests served", ["service", "endpoint", "status"], registry=REGISTRY)
LATENCY = Histogram("demo_request_duration_seconds", "Request latency", ["service", "endpoint"], registry=REGISTRY)
FAULT_ACTIVE = Gauge("demo_fault_active", "1 while a fault is injected", ["service", "kind"], registry=REGISTRY)


class FaultSpec(BaseModel):
    kind: Literal["error", "latency", "outage"]
    error_rate: float = Field(1.0, ge=0, le=1)
    latency_ms: int = Field(0, ge=0, le=30000)
    duration_seconds: int = Field(120, ge=1, le=3600)


class FaultState:
    def __init__(self) -> None:
        self.spec: FaultSpec | None = None
        self.expires_at = 0.0

    def active(self) -> FaultSpec | None:
        if self.spec and time.time() >= self.expires_at:
            self.clear()
        return self.spec

    def set(self, spec: FaultSpec) -> None:
        self.clear()
        self.spec = spec
        self.expires_at = time.time() + spec.duration_seconds
        FAULT_ACTIVE.labels(service=SERVICE_NAME, kind=spec.kind).set(1)

    def clear(self) -> None:
        if self.spec:
            FAULT_ACTIVE.labels(service=SERVICE_NAME, kind=self.spec.kind).set(0)
        self.spec = None
        self.expires_at = 0.0

    def describe(self) -> dict:
        spec = self.active()
        return {
            "service": SERVICE_NAME,
            "reachable": True,
            "fault": spec.model_dump() if spec else None,
            "expires_in_seconds": max(0, int(self.expires_at - time.time())) if spec else 0,
        }


fault = FaultState()
app = FastAPI(title=SERVICE_NAME)


def configure_tracing() -> None:
    if not os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return
    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=Resource.create({"service.name": SERVICE_NAME}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)
    FastAPIInstrumentor.instrument_app(app, excluded_urls="metrics,health")


def trace_headers() -> dict:
    from opentelemetry import propagate

    carrier: dict = {}
    propagate.inject(carrier)
    return carrier


async def apply_fault(endpoint: str) -> Response | None:
    spec = fault.active()
    if spec is None:
        return None
    if spec.kind == "outage":
        return JSONResponse({"detail": f"{SERVICE_NAME} outage injected"}, status_code=503)
    if spec.kind == "latency":
        await asyncio.sleep(spec.latency_ms / 1000)
        return None
    if random.random() < spec.error_rate:
        return JSONResponse({"detail": f"{SERVICE_NAME} error injected on {endpoint}"}, status_code=500)
    return None


@app.middleware("http")
async def record_metrics(request: Request, call_next):
    started = time.perf_counter()
    response = await call_next(request)
    endpoint = request.url.path
    if endpoint.startswith("/api/"):
        REQUESTS.labels(SERVICE_NAME, endpoint, str(response.status_code)).inc()
        LATENCY.labels(SERVICE_NAME, endpoint).observe(time.perf_counter() - started)
    return response


@app.get("/health")
def health() -> dict:
    return {"status": "healthy", "service": SERVICE_NAME, "fault": fault.describe()["fault"]}


@app.get("/metrics")
def metrics() -> Response:
    return Response(generate_latest(REGISTRY), media_type=CONTENT_TYPE_LATEST)


@app.get("/fault")
def get_fault() -> dict:
    return fault.describe()


@app.post("/fault")
def inject_fault(spec: FaultSpec) -> dict:
    fault.set(spec)
    return fault.describe()


@app.delete("/fault")
def clear_fault() -> dict:
    fault.clear()
    return fault.describe()


_auth_client: httpx.AsyncClient | None = None


def auth_client() -> httpx.AsyncClient:
    global _auth_client
    if _auth_client is None:
        _auth_client = httpx.AsyncClient(timeout=2.5, trust_env=False)
    return _auth_client


@app.get("/api/pay")
async def pay(amount: float = 42.0) -> Response:
    injected = await apply_fault("/api/pay")
    if injected is not None:
        return injected
    try:
        auth = await auth_client().get(f"{AUTH_SERVICE_URL}/api/verify", headers=trace_headers())
    except httpx.HTTPError as exc:
        return JSONResponse({"detail": f"auth dependency unreachable: {type(exc).__name__}"}, status_code=502)
    if auth.status_code >= 400:
        return JSONResponse(
            {"detail": f"auth dependency failed with HTTP {auth.status_code}"},
            status_code=502,
        )
    await asyncio.sleep(random.uniform(0.01, 0.05))
    return JSONResponse({"service": SERVICE_NAME, "amount": amount, "status": "authorized"})


configure_tracing()

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=PORT)
