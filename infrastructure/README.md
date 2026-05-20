# Infrastructure

- `docker/payment-service`, `docker/auth-service`: demo services with `/fault` endpoints, Prometheus metrics and OpenTelemetry tracing
- `prometheus/`: scrape configuration and alert rules
- `grafana/`: datasource and dashboard provisioning plus the CascadeIQ Operations dashboard

Production deployment files live in `deploy/`.
