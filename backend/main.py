import logging
import os
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    # Allow backend code to import root-level packages like simulations
    sys.path.append(PROJECT_ROOT)

from api.routes.alerts import router as alerts_router  # noqa: E402
from api.routes.changes import router as changes_router  # noqa: E402
from api.routes.correlations import router as correlations_router  # noqa: E402
from api.routes.faults import router as faults_router  # noqa: E402
from api.routes.incidents import router as incidents_router  # noqa: E402
from api.routes.metrics import router as metrics_router  # noqa: E402
from api.routes.operations import router as operations_router  # noqa: E402
from api.routes.simulations import router as simulations_router  # noqa: E402
from api.routes.telemetry import router as telemetry_router  # noqa: E402
from api.routes.traces import router as traces_router  # noqa: E402
from api.routes.workflows import router as workflows_router  # noqa: E402
from database import ensure_schema  # noqa: E402
from observability.middleware import collect_request_metrics  # noqa: E402
from observability.tracing import configure_tracing  # noqa: E402
from orchestration.ingestion import refresh_active_gauge  # noqa: E402
from telemetry.collector import collector  # noqa: E402

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
ensure_schema()


@asynccontextmanager
async def lifespan(_: FastAPI):
    refresh_active_gauge()
    collector.start()
    yield
    await collector.stop()


app = FastAPI(title="CascadeIQ", version=os.getenv("APP_VERSION", "0.2.0"), lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "*").split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health_check():
    return {"status": "healthy"}


app.include_router(incidents_router)
app.include_router(workflows_router)
app.include_router(simulations_router)
app.include_router(traces_router)
app.include_router(metrics_router)
app.include_router(telemetry_router)
app.include_router(correlations_router)
app.include_router(faults_router)
app.include_router(operations_router)
app.include_router(alerts_router)
app.include_router(changes_router)

app.middleware("http")(collect_request_metrics)
configure_tracing(app)
