#!/usr/bin/env bash
# One-time preparation of an Ubuntu/Debian host for CascadeIQ deployments.
# Usage (as a sudo-capable user): bash bootstrap-host.sh [deploy-user]
set -euo pipefail

DEPLOY_USER="${1:-$USER}"

if ! command -v docker >/dev/null 2>&1; then
  curl -fsSL https://get.docker.com | sh
fi
sudo usermod -aG docker "$DEPLOY_USER"
sudo apt-get update -y
sudo apt-get install -y rsync openssl curl

if command -v ufw >/dev/null 2>&1; then
  sudo ufw allow OpenSSH
  # production: 80 443 3001 9090 16686, staging: 8080 3101 9091 16687
  for port in 80 443 3001 9090 16686 8080 3101 9091 16687; do
    sudo ufw allow "${port}/tcp"
  done
fi

echo "Host ready. Log out and back in so ${DEPLOY_USER} picks up the docker group."
