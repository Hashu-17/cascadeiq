from datetime import datetime, timezone

from pydantic import BaseModel, Field


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class TelemetrySample(BaseModel):
    """A single observation of an API call against a monitored service."""

    service_name: str = Field(min_length=1)
    endpoint: str = "/"
    status_code: int = Field(ge=0, le=599, description="0 means the service was unreachable")
    latency_ms: float = Field(ge=0)
    error: str | None = None
    trace_id: str | None = None
    timestamp: datetime = Field(default_factory=_utc_now)

    @property
    def failed(self) -> bool:
        return self.status_code == 0 or self.status_code >= 500

    @property
    def reachable(self) -> bool:
        return self.status_code != 0


class TelemetryBatch(BaseModel):
    samples: list[TelemetrySample] = Field(min_length=1, max_length=1000)


class ServiceHealth(BaseModel):
    service_name: str
    status: str
    sample_count: int
    error_rate: float
    latency_p95_ms: float
    latency_avg_ms: float
    last_status_code: int | None = None
    last_error: str | None = None
    last_seen: datetime | None = None
    active_incidents: int = 0


class FailureDetection(BaseModel):
    service_name: str
    kind: str
    severity: str
    summary: str
    error_rate: float
    latency_p95_ms: float
    sample_count: int
    evidence: list[str] = Field(default_factory=list)
    trace_ids: list[str] = Field(default_factory=list)
    detected_at: datetime = Field(default_factory=_utc_now)
    incident_id: str | None = None
