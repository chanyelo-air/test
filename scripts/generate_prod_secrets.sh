#!/bin/sh
# 生成生产环境随机密钥（纯 sh，无 set 选项，避免 CRLF 兼容问题）

SECRET=$(openssl rand -hex 32)
JWT=$(openssl rand -hex 32)
AES=$(openssl rand -hex 16)
REDIS=$(openssl rand -hex 16)
DB=$(openssl rand -hex 16)
ADMIN=$(openssl rand -base64 18 | tr -d '/+=' | head -c 16)

printf '%s\n' \
  '# 将以下内容合并到生产 .env（勿提交到 Git）' \
  '' \
  'APP_ENV=production' \
  "SECRET_KEY=${SECRET}" \
  "JWT_SECRET_KEY=${JWT}" \
  "AES_MASTER_KEY=${AES}" \
  "POSTGRES_PASSWORD=${DB}" \
  "REDIS_PASSWORD=${REDIS}" \
  "DEFAULT_ADMIN_PASSWORD=${ADMIN}" \
  '' \
  '# 更新 .env 后执行:' \
  '# docker compose -f docker-compose.prod.yml up -d --force-recreate backend celery'
