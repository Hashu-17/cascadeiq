# Terraform: Google Cloud VM

Creates the host the Deploy workflow targets:

- `e2-medium` Ubuntu 22.04 VM (Docker installed on boot)
- static external IP
- firewall: 80/443 open to everyone; SSH, Grafana, Prometheus, Jaeger and
  Alertmanager only from `admin_cidrs`

## Requirements

- Terraform >= 1.6
- A Google Cloud project with billing enabled and the Compute Engine API on
- `gcloud auth application-default login`

## Usage

```bash
cd deploy/terraform
cp terraform.tfvars.example terraform.tfvars   # set project_id, ssh_public_key, admin_cidrs
terraform init
terraform plan
terraform apply
terraform output
```

Outputs map onto the GitHub environment settings:

| Output | GitHub setting |
| --- | --- |
| `ip_address` | secret `DEPLOY_HOST` |
| `deploy_user` | secret `DEPLOY_USER` |
| `site_address` | variable `SITE_ADDRESS` |

`ssh_public_key` is the `.pub` half of the key whose private half is stored as
`DEPLOY_SSH_KEY`.

## Notes

- State is local (`terraform.tfstate`, gitignored). For a team, add a `gcs` backend.
- `site_address` is `<ip-with-dashes>.sslip.io`, which resolves to the VM and lets
  Caddy get a Let's Encrypt certificate without a domain. To use your own domain,
  create an A record for the IP and set `SITE_ADDRESS` to that name.
- Staging shares this VM on plain HTTP port 8080. Set `staging_ports = true` to open it.
- `terraform destroy` removes everything, including the static IP.
