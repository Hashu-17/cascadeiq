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
| Console / API | 80 | 8080 |
| Grafana | 3001 | 3101 |
| Prometheus | 9090 | 9091 |
| Jaeger | 16686 | 16687 |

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
| `PUBLIC_HOST` | `DEPLOY_HOST` | host used in console links |
| `PUBLIC_URL` | `http://PUBLIC_HOST[:HTTP_PORT]` | environment URL |
| `HTTP_PORT` | 80 / 8080 | |
| `GRAFANA_PORT` | 3001 / 3101 | |
| `PROMETHEUS_PORT` | 9090 / 9091 | |
| `JAEGER_PORT` | 16686 / 16687 | |
| `OBS_BIND` | `0.0.0.0` | `127.0.0.1` to keep observability ports private |
| `AI_ENABLED` | `false` | starts Ollama |
| `DEPLOY_PORT` | 22 | |

Repository variable: `DEPLOY_ENABLED=true`. Without it the rollout job is skipped.

Add required reviewers to `production` to gate releases.

Images are pushed and pulled with `GITHUB_TOKEN`; no registry secret is needed.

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
