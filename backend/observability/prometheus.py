from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Gauge, Histogram, generate_latest

REGISTRY = CollectorRegistry(auto_describe=True)

HTTP_REQUESTS = Counter(
    "cascadeiq_http_requests_total",
    "HTTP requests handled by the CascadeIQ API",
    ["method", "route", "status"],
    registry=REGISTRY,
)
HTTP_LATENCY = Histogram(
    "cascadeiq_http_request_duration_seconds",
    "HTTP request latency for the CascadeIQ API",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
    registry=REGISTRY,
)
INCIDENTS_CREATED = Counter(
    "cascadeiq_incidents_created_total",
    "Incidents ingested by service, severity and source",
    ["service", "severity", "source"],
    registry=REGISTRY,
)
ACTIVE_INCIDENTS = Gauge(
    "cascadeiq_active_incidents",
    "Incidents currently in ACTIVE state",
    ["service"],
    registry=REGISTRY,
)
WORKFLOWS_COMPLETED = Counter(
    "cascadeiq_workflows_total",
    "Workflow executions by terminal status and analysis provider",
    ["status", "provider"],
    registry=REGISTRY,
)
WORKFLOW_DURATION = Histogram(
    "cascadeiq_workflow_duration_seconds",
    "Time spent analysing an incident workflow",
    ["provider"],
    buckets=(0.01, 0.05, 0.1, 0.5, 1, 2.5, 5, 10, 30, 60, 120),
    registry=REGISTRY,
)
FAILURE_DETECTIONS = Counter(
    "cascadeiq_failure_detections_total",
    "API failures detected from continuous telemetry",
    ["service", "kind"],
    registry=REGISTRY,
)
TELEMETRY_SAMPLES = Counter(
    "cascadeiq_telemetry_samples_total",
    "Telemetry samples ingested per service and outcome",
    ["service", "outcome"],
    registry=REGISTRY,
)
SERVICE_UP = Gauge(
    "cascadeiq_service_up",
    "1 when the most recent probe of a service succeeded",
    ["service"],
    registry=REGISTRY,
)
SERVICE_ERROR_RATE = Gauge(
    "cascadeiq_service_error_rate",
    "Error ratio over the telemetry window",
    ["service"],
    registry=REGISTRY,
)
SERVICE_LATENCY_P95 = Gauge(
    "cascadeiq_service_latency_p95_seconds",
    "95th percentile probe latency over the telemetry window",
    ["service"],
    registry=REGISTRY,
)
CORRELATION_CLUSTERS = Gauge(
    "cascadeiq_correlation_clusters",
    "Groups of correlated active incidents spanning services",
    registry=REGISTRY,
)
ALERTS_RECEIVED = Counter(
    "cascadeiq_alerts_received_total",
    "Alertmanager notifications received by the API",
    ["alertname", "severity", "status"],
    registry=REGISTRY,
)
FAULT_INJECTIONS = Counter(
    "cascadeiq_fault_injections_total",
    "Fault injections requested through CascadeIQ",
    ["service", "kind"],
    registry=REGISTRY,
)


def render_latest() -> tuple[bytes, str]:
    return generate_latest(REGISTRY), CONTENT_TYPE_LATEST
