# 国内网络下快速构建（PowerShell）
$Root = Split-Path $PSScriptRoot -Parent

Write-Host "==> backend"
docker build -t opsplatform-backend:latest `
  --no-cache `
  --build-arg USE_CN_MIRROR=1 `
  --build-arg PIP_INDEX=https://pypi.tuna.tsinghua.edu.cn/simple `
  "$Root\backend"

Write-Host "==> frontend"
docker build -t opsplatform-frontend:latest `
  --build-arg NPM_REGISTRY=https://registry.npmmirror.com `
  "$Root\frontend"

Write-Host "Done. 启动: docker compose up -d"
