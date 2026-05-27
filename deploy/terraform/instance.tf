locals {
  # Free hostname that resolves to the static IP, so Caddy can obtain a
  # Let's Encrypt certificate without buying a domain.
  site_address = "${replace(google_compute_address.main.address, ".", "-")}.sslip.io"
}

resource "google_compute_instance" "main" {
  name         = var.name
  machine_type = var.machine_type
  zone         = var.zone
  tags         = [var.name]

  boot_disk {
    initialize_params {
      image = "ubuntu-os-cloud/ubuntu-2204-lts"
      size  = var.disk_size_gb
      type  = "pd-balanced"
    }
  }

  network_interface {
    network = "default"

    access_config {
      nat_ip = google_compute_address.main.address
    }
  }

  metadata = {
    enable-oslogin = "FALSE"
    ssh-keys       = "${var.deploy_user}:${trimspace(var.ssh_public_key)}"
  }

  metadata_startup_script = file("${path.module}/startup.sh")

  shielded_instance_config {
    enable_secure_boot          = true
    enable_vtpm                 = true
    enable_integrity_monitoring = true
  }

  allow_stopping_for_update = true
}
