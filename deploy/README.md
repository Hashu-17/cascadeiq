# Deploying CascadeIQ

CascadeIQ deploys as a Docker Compose stack on any Linux host you can reach
over SSH (a cloud VM with 2 vCPU and 4 GB RAM is enough without Ollama; allow
8 GB or more with AI reasoning enabled).

The `Deploy` GitHub Actions workflow builds the four application images, pushes
them to GitHub Container Registry, copies this folder plus `infrastructure/` to
the host and runs `deploy.sh`. Every run is recorded against a GitHub
environment, so the repository's **Deployments** page shows what is live in
`staging` and `production`, the commit it came from, the workflow log and the
public URL.

| Trigger | Environment |
| --- | --- |
| Testing workflow passes on `main` | `staging` |
| Testing workflow passes on a `v*` tag | `production` |
| Manual run (Actions > Deploy > Run workflow) | chosen environment, optional image tag for rollback |

## 1. Prepare the host

```bash
# on the server, as a sudo-capable user
curl -fsSLO https://raw.githubusercontent.com/<owner>/<repo>/main/deploy/bootstrap-host.sh
bash bootstrap-host.sh deploy      # installs Docker, rsync, opens ports with ufw
```

Log out and back in so the deploy user can run `docker` without sudo.

Create a key pair for GitHub Actions and authorise it on the host:

```bash
ssh-keygen -t ed25519 -f cascadeiq_deploy -N "" -C "github-actions"
cat cascadeiq_deploy.pub >> ~/.ssh/authorized_keys     # on the host, for the deploy user
```

Open these ports in your cloud firewall/security group as well:

| | production | staging |
| --- | --- | --- |
| Operations UI and API | 80 | 8080 |
| Grafana | 3001 | 3101 |
| Prometheus | 9090 | 9091 |
| Jaeger | 16686 | 16687 |

One host can run both environments side by side; they use separate Compose
projects, volumes and ports.

## 2. Configure GitHub

In the repository go to **Settings > Environments** and create `staging` and
`production`. For each environment add:

**Secrets**

| Name | Value |
| --- | --- |
| `DEPLOY_HOST` | Server IP or DNS name |
| `DEPLOY_USER` | SSH user (for example `deploy`) |
| `DEPLOY_SSH_KEY` | Contents of the private key `cascadeiq_deploy` |

**Variables (optional)**

| Name | Purpose |
| --- | --- |
| `PUBLIC_HOST` | Hostname shown in UI links if different from `DEPLOY_HOST` |
| `PUBLIC_URL` | Full URL shown on the Deployments page (for example `https://ops.example.com`) |
| `HTTP_PORT`, `GRAFANA_PORT`, `PROMETHEUS_PORT`, `JAEGER_PORT` | Override the default ports above |
| `OBS_BIND` | `127.0.0.1` keeps Grafana, Prometheus and Jaeger off the public interface |
| `AI_ENABLED` | `true` runs Ollama and the LangGraph reasoning graph |
| `DEPLOY_PORT` | SSH port if not 22 |

For `production`, enable **Required reviewers** under deployment protection
rules. Production runs then wait for approval and show as *Waiting* on the
Deployments page until someone approves them.

Finally add a repository variable (**Settings > Secrets and variables >
Actions > Variables**): `DEPLOY_ENABLED` = `true`. Until it is set the Deploy
workflow only plans the release and skips the rollout, so tests can run on a
fresh fork without failing deployments.

The workflow uses the built-in `GITHUB_TOKEN` to push images and to let the
host pull them for the duration of the deployment, so no registry secret is
required.

## 3. Ship

```bash
git push origin main                 # Testing -> Deploy to staging
git tag v1.0.0 && git push origin v1.0.0   # Testing -> Deploy to production
```

Rollback: Actions > Deploy > Run workflow, pick the environment and enter a
previous image tag such as `sha-1a2b3c4` (listed in the Deployments history and
in `releases.log` on the host). `deploy.sh` also rolls back automatically when
the post-deploy smoke test fails.

## Manual deployment without GitHub Actions

```bash
rsync -az deploy infrastructure deploy@server:cascadeiq-production/
ssh deploy@server
cd cascadeiq-production/deploy
cp .env.example release.env    # set IMAGE_NAMESPACE, IMAGE_TAG and PUBLIC_HOST
echo "$TOKEN" | GHCR_USER=<github-user> GHCR_TOKEN=$(cat) bash deploy.sh
```

`deploy.sh` generates `secrets.env` with random PostgreSQL and Grafana
passwords on the first run; read it on the host to log in to Grafana as
`admin`.

## Files

| File | Purpose |
| --- | --- |
| `docker-compose.prod.yml` | Production stack built from published images |
| `deploy.sh` | Pull, start, smoke test and roll back on failure |
| `smoke_test.sh` | UI, API, telemetry and fault target checks |
| `bootstrap-host.sh` | One-time Docker and firewall setup |
| `.env.example` | Release settings for manual deploys |
