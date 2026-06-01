#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

echo "==> backend"
docker build -t opsplatform-backend:latest \
  --no-cache \
  --build-arg USE_CN_MIRROR=1 \
  --build-arg PIP_INDEX=https://pypi.tuna.tsinghua.edu.cn/simple \
  "${ROOT}/backend"

echo "==> frontend"
docker build -t opsplatform-frontend:latest \
  --build-arg NPM_REGISTRY=https://registry.npmmirror.com \
  "${ROOT}/frontend"

echo "Done. 启动: docker compose up -d"
