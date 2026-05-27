resource "google_compute_address" "main" {
  name   = "${var.name}-ip"
  region = var.region
}

resource "google_compute_firewall" "web" {
  name    = "${var.name}-web"
  network = "default"

  allow {
    protocol = "tcp"
    ports    = concat(["80", "443"], var.staging_ports ? ["8080"] : [])
  }

  source_ranges = ["0.0.0.0/0"]
  target_tags   = [var.name]
}

resource "google_compute_firewall" "admin" {
  name    = "${var.name}-admin"
  network = "default"

  allow {
    protocol = "tcp"
    # ssh, Grafana, Prometheus, Jaeger, Alertmanager (production, then staging)
    ports = ["22", "3001", "9090", "9093", "16686", "3101", "9091", "9094", "16687"]
  }

  source_ranges = var.admin_cidrs
  target_tags   = [var.name]
}
