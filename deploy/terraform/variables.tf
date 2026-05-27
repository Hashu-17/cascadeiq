variable "project_id" {
  description = "Google Cloud project that will own the resources"
  type        = string
}

variable "region" {
  description = "Region for the static IP"
  type        = string
  default     = "us-central1"
}

variable "zone" {
  description = "Zone for the VM"
  type        = string
  default     = "us-central1-a"
}

variable "name" {
  description = "Prefix for resource names"
  type        = string
  default     = "cascadeiq"
}

variable "machine_type" {
  description = "VM size; e2-medium (2 vCPU, 4 GB) runs the stack without Ollama"
  type        = string
  default     = "e2-medium"
}

variable "disk_size_gb" {
  description = "Boot disk size"
  type        = number
  default     = 40
}

variable "deploy_user" {
  description = "Linux user the Deploy workflow connects as"
  type        = string
  default     = "deploy"
}

variable "ssh_public_key" {
  description = "Public key authorised for deploy_user (contents of cascadeiq_deploy.pub)"
  type        = string
}

variable "admin_cidrs" {
  description = "CIDR ranges allowed to reach SSH, Grafana, Prometheus, Jaeger and Alertmanager, e.g. [\"203.0.113.7/32\"]"
  type        = list(string)

  validation {
    condition     = length(var.admin_cidrs) > 0 && !contains(var.admin_cidrs, "0.0.0.0/0")
    error_message = "Provide at least one admin CIDR and do not use 0.0.0.0/0."
  }
}

variable "staging_ports" {
  description = "Also open the plain-HTTP staging port (8080) to the internet"
  type        = bool
  default     = false
}
