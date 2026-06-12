#!/bin/sh
set -e

CONCURRENCY="${CELERY_CONCURRENCY:-2}"
if command -v python >/dev/null 2>&1; then
  PY_CONCURRENCY=$(python -m app.celery_worker_config 2>&1 || true)
  case "$PY_CONCURRENCY" in
    ''|*[!0-9]*)
      echo "[celery] warn: could not read concurrency from DB (${PY_CONCURRENCY:-empty}), using CELERY_CONCURRENCY=${CONCURRENCY}" >&2
      ;;
    *)
      CONCURRENCY="$PY_CONCURRENCY"
      ;;
  esac
fi

echo "[celery] starting worker with concurrency=${CONCURRENCY}"
exec celery -A app.tasks.celery_app.celery_app worker --loglevel=info --concurrency="${CONCURRENCY}"
