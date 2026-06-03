#!/bin/sh
set -e

# 挂载的 backend_data 卷首次创建时属 root，需先修正权限再以 app 用户运行
if [ "$(id -u)" = "0" ]; then
  mkdir -p /app/data/builds /app/data/branding /app/data/uploads/branding
  chown -R app:app /app/data

  # gosu 会丢弃 compose group_add 的附加组，需把 app 加入 docker.sock 所在组
  for sock in /var/run/docker.sock /run/docker.sock; do
    if [ -S "$sock" ]; then
      SOCK_GID=$(stat -c '%g' "$sock" 2>/dev/null || stat -f '%g' "$sock" 2>/dev/null || true)
      if [ -n "$SOCK_GID" ]; then
        GROUP_NAME=$(getent group "$SOCK_GID" | cut -d: -f1)
        if [ -z "$GROUP_NAME" ]; then
          GROUP_NAME=dockersock
          groupadd -g "$SOCK_GID" "$GROUP_NAME" 2>/dev/null || GROUP_NAME=$(getent group "$SOCK_GID" | cut -d: -f1)
        fi
        if [ -n "$GROUP_NAME" ]; then
          usermod -aG "$GROUP_NAME" app 2>/dev/null || true
        fi
      fi
      break
    fi
  done

  exec gosu app "$0" "$@"
fi

if [ -n "${DATABASE_URL}" ] && echo "${DATABASE_URL}" | grep -qi postgres; then
  echo "[entrypoint] waiting for PostgreSQL..."
  python <<'PY'
import os
import sys
import time
from urllib.parse import urlparse

url = os.environ.get("DATABASE_URL", "")
if "postgres" not in url.lower():
    sys.exit(0)

parsed = urlparse(url.replace("+psycopg2", ""))
host = parsed.hostname or "postgres"
port = parsed.port or 5432
user = parsed.username or "opsplatform"
password = parsed.password or ""
dbname = (parsed.path or "/opsplatform").lstrip("/")

import psycopg2

for i in range(60):
    try:
        conn = psycopg2.connect(
            host=host,
            port=port,
            user=user,
            password=password,
            dbname=dbname,
            connect_timeout=3,
        )
        conn.close()
        print("[entrypoint] PostgreSQL is ready")
        break
    except Exception as exc:
        if i == 59:
            print(f"[entrypoint] PostgreSQL not ready: {exc}", file=sys.stderr)
            sys.exit(1)
        time.sleep(2)
PY
fi

mkdir -p /app/data/builds /app/data/branding /app/data/uploads/branding

if { [ -S /var/run/docker.sock ] || [ -S /run/docker.sock ]; } && ! command -v docker >/dev/null 2>&1; then
  echo "[entrypoint] ERROR: docker.sock 已挂载但容器内无 docker 命令，请无缓存重建 backend 镜像" >&2
  exit 127
fi
if { [ -S /var/run/docker.sock ] || [ -S /run/docker.sock ]; } && command -v docker >/dev/null 2>&1; then
  if ! docker compose version >/dev/null 2>&1 && ! command -v docker-compose >/dev/null 2>&1; then
    echo "[entrypoint] WARN: docker.sock 已挂载但无 docker compose / docker-compose，界面一键扩容将失败" >&2
  fi
fi

# 仅 backend（uvicorn）启动前初始化数据库；celery 依赖 backend healthy 后启动
case " $* " in
  *" uvicorn "*)
    echo "[entrypoint] bootstrap database..."
    python -m app.bootstrap
    ;;
esac

exec "$@"
