# Deployment

## Requirements

- Linux host with SSH access (Ubuntu 22.04+ tested)
- 2 vCPU / 4 GB RAM, or 8 GB+ with `AI_ENABLED=true`
- Docker Engine with the Compose plugin (`bootstrap-host.sh` installs it)

## How it works

1. `Testing` passes on `main` or a `v*` tag
2. `Deploy` builds and pushes images to `ghcr.io/<owner>/cascadeiq-*`
3. `deploy/` and `infrastructure/` are synced to the host over SSH
4. `deploy.sh` pulls the images, restarts the stack, runs `smoke_test.sh` and rolls back on failure

| Trigger | Environment |
| --- | --- |
| push to `main` | `staging` |
| tag `v*` | `production` |
| manual dispatch | either, optional `image_tag` for rollback |

## Provision the host (Terraform)

`terraform/` creates the Google Cloud VM, static IP and firewall rules and
prints the values for the GitHub secrets. See [terraform/README.md](terraform/README.md).
Skip this section if you already have a Linux host.

## Host setup

```bash
bash bootstrap-host.sh deploy
```

Re-login afterwards so `deploy` is in the `docker` group.

Generate a key for Actions and authorise it on the host:

```bash
ssh-keygen -t ed25519 -f cascadeiq_deploy -N "" -C github-actions
cat cascadeiq_deploy.pub >> ~/.ssh/authorized_keys
```

Ports (open them in your cloud firewall too):

| Service | production | staging |
| --- | --- | --- |
| Console / API | 80, 443 | 8080 |
| Grafana | 3001 | 3101 |
| Prometheus | 9090 | 9091 |
| Jaeger | 16686 | 16687 |
| Alertmanager | 9093 | 9094 |

Both environments can share one host.

## GitHub configuration

Create the `staging` and `production` environments under **Settings > Environments**.

Secrets (per environment):

| Name | Value |
| --- | --- |
| `DEPLOY_HOST` | host IP or DNS name |
| `DEPLOY_USER` | SSH user |
| `DEPLOY_SSH_KEY` | private key (`cascadeiq_deploy`) |

Variables (per environment, optional):

| Name | Default | Notes |
| --- | --- | --- |
| `SITE_ADDRESS` | `:80` | hostname for automatic HTTPS, see below |
| `PUBLIC_HOST` | `DEPLOY_HOST` | host used in console links |
| `PUBLIC_URL` | `http://PUBLIC_HOST[:HTTP_PORT]` | environment URL |
| `HTTP_PORT` | 80 / 8080 | |
| `GRAFANA_PORT` | 3001 / 3101 | |
| `PROMETHEUS_PORT` | 9090 / 9091 | |
| `JAEGER_PORT` | 16686 / 16687 | |
| `ALERTMANAGER_PORT` | 9093 / 9094 | |
| `HTTPS_PORT` | 443 / 8443 | |
| `OBS_BIND` | `0.0.0.0` | `127.0.0.1` to keep observability ports private |
| `AI_ENABLED` | `false` | starts Ollama |
| `DEPLOY_PORT` | 22 | |

Repository variable: `DEPLOY_ENABLED=true`. Without it the rollout job is skipped.

Add required reviewers to `production` to gate releases.

Images are pushed and pulled with `GITHUB_TOKEN`; no registry secret is needed.

## HTTPS and access control

Caddy fronts the console and API. Set `SITE_ADDRESS` on the `production`
environment to a hostname and Caddy requests a Let's Encrypt certificate and
redirects HTTP to HTTPS; ports 80 and 443 must be reachable from the internet.

- No domain: use `<ip-with-dashes>.sslip.io` (`terraform output site_address`),
  e.g. `34-1-2-3.sslip.io`.
- Own domain: create an A record to the host and use that name.
- Staging keeps `:80` (plain HTTP on 8080).

Changing faults (`POST`/`DELETE /api/faults/*`) requires basic auth, user
`admin`. The password is `ADMIN_PASSWORD` in `secrets.env` on the host. Reads
stay open. Grafana, Prometheus, Jaeger and Alertmanager are not behind Caddy:
restrict them with the firewall or `OBS_BIND=127.0.0.1` and an SSH tunnel.

## Releasing

```bash
git push origin main                       # staging
git tag v1.0.0 && git push origin v1.0.0   # production
```

Rollback: run `Deploy` manually with a previous `image_tag` (e.g. `sha-1a2b3c4`).
Past tags are listed in `releases.log` on the host.

## Manual deploy

```bash
rsync -az deploy infrastructure deploy@host:cascadeiq-production/
ssh deploy@host
cd cascadeiq-production/deploy
cp .env.example release.env   # set IMAGE_NAMESPACE, IMAGE_TAG, PUBLIC_HOST
GHCR_USER=<user> GHCR_TOKEN=<token> bash deploy.sh
```

`secrets.env` (Postgres and Grafana admin passwords) is generated on first run.
