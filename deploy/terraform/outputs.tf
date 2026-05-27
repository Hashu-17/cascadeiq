output "ip_address" {
  description = "Static public IP. Use as the DEPLOY_HOST secret."
  value       = google_compute_address.main.address
}

output "site_address" {
  description = "Free hostname for the SITE_ADDRESS variable (Caddy requests a certificate for it)"
  value       = local.site_address
}

output "deploy_user" {
  description = "Use as the DEPLOY_USER secret"
  value       = var.deploy_user
}

output "console_url" {
  value = "https://${local.site_address}"
}
