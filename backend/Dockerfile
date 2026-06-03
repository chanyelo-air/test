# syntax=docker/dockerfile:1
# 国内加速：
#   docker build --build-arg USE_CN_MIRROR=1 \
#     --build-arg PIP_INDEX=https://pypi.tuna.tsinghua.edu.cn/simple \
#     -t opsplatform-backend:latest ./backend
# Git 编译镜像（Drone 模式）需 docker CLI + 挂载 /var/run/docker.sock

ARG USE_CN_MIRROR=0
ARG PIP_INDEX=https://pypi.org/simple
ARG DOCKER_VERSION=27.5.1
ARG COMPOSE_VERSION=2.24.5

FROM python:3.12-slim-bookworm AS builder

ARG PIP_INDEX
WORKDIR /build

COPY requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --prefix=/install -i "${PIP_INDEX}" -r requirements.txt


FROM python:3.12-slim-bookworm AS runtime

ARG USE_CN_MIRROR
ARG DOCKER_VERSION
ARG COMPOSE_VERSION

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    APP_ENV=production \
    UVICORN_WORKERS=2 \
    UVICORN_HOST=0.0.0.0 \
    UVICORN_PORT=8000 \
    DOCKER_CLI_PLUGIN_EXTRA_DIRS=/usr/local/lib/docker/cli-plugins

WORKDIR /app

RUN if [ "${USE_CN_MIRROR}" = "1" ]; then \
      rm -f /etc/apt/sources.list.d/debian.sources; \
      printf '%s\n' \
        'deb http://mirrors.aliyun.com/debian bookworm main' \
        'deb http://mirrors.aliyun.com/debian-security bookworm-security main' \
        > /etc/apt/sources.list; \
    fi; \
    apt-get update; \
    apt-get install -y --no-install-recommends \
        libpq5 \
        git \
        openssh-client \
        curl \
        ca-certificates \
        gosu; \
    DOCKER_URL="https://download.docker.com/linux/static/stable/x86_64/docker-${DOCKER_VERSION}.tgz"; \
    if [ "${USE_CN_MIRROR}" = "1" ]; then \
      DOCKER_URL="https://mirrors.aliyun.com/docker-ce/linux/static/stable/x86_64/docker-${DOCKER_VERSION}.tgz"; \
    fi; \
    curl -fsSL "${DOCKER_URL}" | tar xz -C /usr/local/bin --strip-components=1 docker/docker; \
    docker --version; \
    mkdir -p /usr/local/lib/docker/cli-plugins; \
    COMPOSE_URL="https://github.com/docker/compose/releases/download/v${COMPOSE_VERSION}/docker-compose-linux-x86_64"; \
    if [ "${USE_CN_MIRROR}" = "1" ]; then \
      COMPOSE_URL="https://mirror.ghproxy.com/https://github.com/docker/compose/releases/download/v${COMPOSE_VERSION}/docker-compose-linux-x86_64"; \
    fi; \
    curl -fsSL "${COMPOSE_URL}" -o /usr/local/lib/docker/cli-plugins/docker-compose; \
    chmod +x /usr/local/lib/docker/cli-plugins/docker-compose; \
    ln -sf /usr/local/lib/docker/cli-plugins/docker-compose /usr/local/bin/docker-compose; \
    docker compose version; \
    docker-compose version; \
    if ! getent group app >/dev/null; then groupadd --gid 1000 app; fi; \
    if ! getent passwd app >/dev/null; then useradd --uid 1000 --gid app --create-home --shell /bin/bash app; fi; \
    rm -rf /var/lib/apt/lists/*

COPY --from=builder /install /usr/local
COPY --chown=app:app . .

RUN sed -i 's/\r$//' /app/docker-entrypoint.sh /app/scripts/celery-worker-entrypoint.sh \
    && chmod +x /app/docker-entrypoint.sh /app/scripts/celery-worker-entrypoint.sh \
    && mkdir -p /app/data/builds /app/data/branding /app/data/uploads/branding \
    && chown -R app:app /app/data

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=45s --retries=3 \
    CMD curl -fsS "http://127.0.0.1:${UVICORN_PORT}/health" || exit 1

ENTRYPOINT ["sh", "/app/docker-entrypoint.sh"]
CMD ["sh", "-c", "exec uvicorn app.main:app --host ${UVICORN_HOST} --port ${UVICORN_PORT} --workers ${UVICORN_WORKERS} --proxy-headers --forwarded-allow-ips='*'"]
