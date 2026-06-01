#!/bin/sh
set -e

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

mkdir -p /app/data/builds /app/data/branding
exec "$@"
