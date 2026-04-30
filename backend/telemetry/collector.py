"""Continuous telemetry ingestion from monitored containerised services.

Every cycle the collector issues a few probe requests against each target,
records status and latency into the telemetry store, then runs failure
detection. Probes carry W3C trace context so the call path shows up in
Jaeger next to the downstream service spans.
"""
from __future__ import annotations

import asyncio
import logging
import time
from urllib.parse import urlparse

import httpx

from observability.tracing import current_trace_id, inject_headers, span
from telemetry.models import TelemetrySample
from telemetry.settings import TelemetrySettings, telemetry_settings
from telemetry.store import TelemetryStore, telemetry_store

logger = logging.getLogger(__name__)


async def probe(client: httpx.AsyncClient, service: str, url: str) -> TelemetrySample:
    endpoint = urlparse(url).path or "/"
    with span("telemetry.probe", **{"service.target": service, "http.url": url}) as current:
        trace_id = current_trace_id()
        started = time.perf_counter()
        try:
            response = await client.get(url, headers=inject_headers())
            latency_ms = (time.perf_counter() - started) * 1000
            error = None
            if response.status_code >= 500:
                error = response.text[:200] or f"HTTP {response.status_code}"
            current.set_attribute("http.status_code", response.status_code)
            return TelemetrySample(
                service_name=service,
                endpoint=endpoint,
                status_code=response.status_code,
                latency_ms=latency_ms,
                error=error,
                trace_id=trace_id,
            )
        except httpx.HTTPError as exc:
            latency_ms = (time.perf_counter() - started) * 1000
            current.set_attribute("error", True)
            return TelemetrySample(
                service_name=service,
                endpoint=endpoint,
                status_code=0,
                latency_ms=latency_ms,
                error=f"{type(exc).__name__}: {exc}"[:200],
                trace_id=trace_id,
            )


class TelemetryCollector:
    def __init__(
        self,
        config: TelemetrySettings = telemetry_settings,
        store: TelemetryStore = telemetry_store,
    ) -> None:
        self.config = config
        self.store = store
        self.cycles = 0
        self.last_cycle_at: float | None = None
        self._task: asyncio.Task | None = None
        self._stopping = asyncio.Event()

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    async def collect_once(self, client: httpx.AsyncClient) -> list[TelemetrySample]:
        jobs = [
            probe(client, service, url)
            for service, url in self.config.targets.items()
            for _ in range(self.config.probes_per_cycle)
        ]
        samples = await asyncio.gather(*jobs)
        for sample in samples:
            self.store.add(sample)
        self.cycles += 1
        self.last_cycle_at = time.time()
        return list(samples)

    async def _run(self) -> None:
        from telemetry.pipeline import detect_all

        timeout = httpx.Timeout(self.config.probe_timeout_seconds)
        async with httpx.AsyncClient(timeout=timeout) as client:
            while not self._stopping.is_set():
                try:
                    await self.collect_once(client)
                    await asyncio.to_thread(detect_all)
                except Exception:  # noqa: BLE001
                    logger.exception("Telemetry cycle failed")
                try:
                    await asyncio.wait_for(self._stopping.wait(), timeout=self.config.interval_seconds)
                except asyncio.TimeoutError:
                    pass

    def start(self) -> bool:
        if not self.config.enabled or not self.config.targets or self.running:
            return False
        self._stopping.clear()
        self._task = asyncio.create_task(self._run(), name="telemetry-collector")
        logger.info("Telemetry collector started for %s", ", ".join(self.config.targets))
        return True

    async def stop(self) -> None:
        if self._task is None:
            return
        self._stopping.set()
        try:
            await asyncio.wait_for(self._task, timeout=self.config.probe_timeout_seconds + 2)
        except asyncio.TimeoutError:
            self._task.cancel()
        self._task = None

    def status(self) -> dict:
        return {
            "enabled": self.config.enabled,
            "running": self.running,
            "targets": self.config.targets,
            "interval_seconds": self.config.interval_seconds,
            "cycles": self.cycles,
            "last_cycle_at": self.last_cycle_at,
        }


collector = TelemetryCollector()
