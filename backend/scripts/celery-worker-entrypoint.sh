#!/bin/sh
set -e

CONCURRENCY="${CELERY_CONCURRENCY:-2}"
if command -v python >/dev/null 2>&1; then
  PY_CONCURRENCY=$(python -m app.celery_worker_config 2>/dev/null || true)
  if [ -n "$PY_CONCURRENCY" ]; then
    CONCURRENCY="$PY_CONCURRENCY"
  fi
fi

echo "[celery] starting worker with concurrency=${CONCURRENCY}"
exec celery -A app.tasks.celery_app.celery_app worker --loglevel=info --concurrency="${CONCURRENCY}"
