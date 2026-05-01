import asyncio

import httpx

from telemetry.collector import TelemetryCollector
from telemetry.settings import TelemetrySettings
from telemetry.store import TelemetryStore


def _handler(request: httpx.Request) -> httpx.Response:
    if request.url.host == "auth.test":
        return httpx.Response(503, text="auth-service outage injected")
    if request.url.host == "down.test":
        raise httpx.ConnectError("connection refused", request=request)
    assert "traceparent" in request.headers
    return httpx.Response(200, json={"ok": True})


def test_collect_once_probes_every_target():
    config = TelemetrySettings(
        targets={"payment-service": "http://pay.test/api/pay",
                 "auth-service": "http://auth.test/api/verify",
                 "ledger": "http://down.test/api/ping"},
        probes_per_cycle=2,
    )
    store = TelemetryStore(window_size=10)
    collector = TelemetryCollector(config=config, store=store)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
            return await collector.collect_once(client)

    samples = asyncio.run(run())

    assert len(samples) == 6
    assert collector.cycles == 1
    assert store.health("payment-service").status == "healthy"
    assert store.health("auth-service").error_rate == 1.0
    ledger = store.window("ledger")
    assert ledger[0].status_code == 0 and "ConnectError" in ledger[0].error
    assert store.health("ledger").status == "down"


def test_collector_does_not_start_without_targets():
    collector = TelemetryCollector(config=TelemetrySettings(targets={}, enabled=True))
    assert collector.start() is False
    assert collector.status()["running"] is False
