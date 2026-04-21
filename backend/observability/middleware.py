from time import perf_counter

from fastapi import Request
from starlette.routing import Match

from observability.metrics import record_request


def _route_template(request: Request) -> str:
    route = request.scope.get("route")
    if getattr(route, "path", None):
        return route.path
    for candidate in request.app.router.routes:
        match, _ = candidate.matches(request.scope)
        if match == Match.FULL:
            return getattr(candidate, "path", "unmatched")
    return "unmatched"


async def collect_request_metrics(request: Request, call_next):
    started = perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        return response
    finally:
        duration_ms = (perf_counter() - started) * 1000
        record_request(_route_template(request), duration_ms, status_code, request.method)
