from fastapi import APIRouter, Response

from observability.metrics import snapshot_metrics
from observability.prometheus import render_latest

router = APIRouter(tags=["observability"])


@router.get("/metrics", include_in_schema=False)
def prometheus_metrics() -> Response:
    payload, content_type = render_latest()
    return Response(content=payload, media_type=content_type)


@router.get("/api/metrics/summary")
def metrics_summary() -> dict:
    return snapshot_metrics()
