#!/usr/bin/env bash
# Runs as root on every boot; installs Docker once.
set -euo pipefail

if ! command -v docker >/dev/null 2>&1; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -y
  apt-get install -y rsync openssl curl
  curl -fsSL https://get.docker.com | sh
fi

id deploy >/dev/null 2>&1 && usermod -aG docker deploy || true
systemctl enable --now docker
