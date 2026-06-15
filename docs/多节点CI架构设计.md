# OpsPlatform 多节点 Docker CI/CD 架构设计

## 1. 拓扑设计

### 1.1 多节点架构总览

```mermaid
flowchart TB
    subgraph Dev["开发者"]
        Dev1["Developer A"]
        Dev2["Developer B"]
    end

    subgraph Git["代码托管"]
        GH["GitHub / GitLab"]
    end

    subgraph CI["CI 集群 · 构建平面"]
        direction TB
        CM["CI Manager\n(GitLab Runner / Drone)"]
        BN1["Build Node 1\nDocker BuildKit"]
        BN2["Build Node 2\nDocker BuildKit"]
        BN3["Build Node 3\nDocker BuildKit"]
        CM --> BN1
        CM --> BN2
        CM --> BN3
    end

    subgraph Registry["镜像仓库"]
        HR["Harbor Registry\n┌─────────────┐\n│  backend     │\n│  frontend    │\n│  compile-*   │\n│  ────────    │\n│  Trivy 扫描  │\n│  镜像签名    │\n└─────────────┘"]
    end

    subgraph Manager["管理平面"]
        MG["Management Node\n┌──────────────────┐\n│  Docker Swarm    │\n│  Manager         │\n│  (Raft quorum)   │\n└──────────────────┘"]
    end

    subgraph Worker["运行平面 · 业务节点"]
        W1["Worker Node 1\n┌──────────────┐\n│  frontend     │\n│  backend x 2  │\n│  celery x 4   │\n└──────────────┘"]
        W2["Worker Node 2\n┌──────────────┐\n│  backend x 2  │\n│  celery x 4   │\n└──────────────┘"]
        W3["Worker Node 3\n┌──────────────┐\n│  backend x 2  │\n│  celery x 4   │\n└──────────────┘"]
    end

    subgraph Storage["数据平面"]
        PGm["PostgreSQL\nPrimary"]
        PGs["PostgreSQL\nStandby × 2"]
        RS["Redis Sentinel\n3 nodes"]
        NFS["NFS Server\n/backend_data\n/workspace"]
        TO["对象存储\nS3/MinIO\n(录像/构建产物)"]
    end

    subgraph LB["接入层"]
        SLB["负载均衡\n(云 LB / Traefik)\nsticky sessions"]
    end

    Dev1 --> GH
    Dev2 --> GH
    GH -->|Webhook| CM
    CM -->|调度构建| BN1
    CM -->|调度构建| BN2
    CM -->|调度构建| BN3
    BN1 -->|docker push| HR
    BN2 -->|docker push| HR
    BN3 -->|docker push| HR
    HR -->|镜像自动同步| Worker
    MG --> W1
    MG --> W2
    MG --> W3
    SLB --> W1
    SLB --> W2
    SLB --> W3
    W1 --> PGm
    W2 --> PGm
    W3 --> PGm
    PGm --> PGs
    W1 --> RS
    W2 --> RS
    W3 --> RS
    W1 --> NFS
    W2 --> NFS
    W3 --> NFS
    W1 --> TO
    W2 --> TO
    W3 --> TO
    NFS --> TO
```

### 1.2 节点角色划分

| 节点类型 | 角色 | 数量 | 规格建议 | 核心职责 |
|----------|------|------|----------|----------|
| **CI Manager** | 管理 | 1（+1 备） | 4C/8G | 接收 Webhook，调度构建任务，管理构建节点池 |
| **Build Node** | 构建 | 2~N | 8C/16G+ | 并行 docker build、单元测试、镜像扫描 |
| **Swarm Manager** | 管理 | 3（quorum） | 4C/8G | Swarm Raft 管理、服务声明、滚动更新 |
| **Worker Node** | 运行 | 3~N | 8C/16G+ | 运行业务容器：backend/celery/frontend |
| **NFS Server** | 存储 | 1+1 备 | 4C/8G + 大容量 | 共享 backend_data、构建 workspace |
| **DB/Redis** | 数据 | 按需 | 高规格 | PostgreSQL 主从 + Redis Sentinel |
| **Monitor Node** | 监控 | 1 | 4C/8G | Prometheus + Grafana + Loki + AlertManager |

### 1.3 网络拓扑与通信方式

```mermaid
flowchart LR
    subgraph VLAN_CI["VLAN CI · 10.10.1.0/24"]
        CM["CI Manager :10"]
        BN1["Build Node 1 :11"]
        BN2["Build Node 2 :12"]
    end

    subgraph VLAN_OPS["VLAN Ops · 10.10.2.0/24"]
        M1["Swarm Mgr1 :20"]
        M2["Swarm Mgr2 :21"]
        M3["Swarm Mgr3 :22"]
        W1["Worker 1 :23"]
        W2["Worker 2 :24"]
        W3["Worker 3 :25"]
    end

    subgraph VLAN_DB["VLAN DB · 10.10.3.0/24"]
        PG1["PostgreSQL Primary :30"]
        PG2["PostgreSQL Standby :31"]
        RS1["Redis Sentinel :32"]
        RS2["Redis Sentinel :33"]
        RS3["Redis Sentinel :34"]
        NFS1["NFS :35"]
    end

    subgraph VLAN_MON["VLAN Monitor · 10.10.4.0/24"]
        PM["Prometheus :40"]
        GF["Grafana :41"]
        LK["Loki :42"]
    end

    subgraph VLAN_PUB["VLAN Public · 10.10.100.0/24"]
        LB["Load Balancer :100"]
    end

    CM -->|HTTPS 6443| VLAN_PUB
    BN1 -->|2375 TLS| Registry
    BN2 -->|2375 TLS| Registry
    W1 -->|26379| RS1
    W2 -->|26379| RS2
    W3 -->|26379| RS3
    M1 -->|2377| W1
    M1 -->|2377| W2
    M1 -->|2377| W3
    W1 -->|5432| PG1
    W2 -->|2049| NFS1
    W3 -->|2049| NFS1

    subgraph Registry["Harbor · 10.10.1.5"]
        HR
    end
```

| 通信链路 | 协议 | 端口 | 安全 |
|----------|------|------|------|
| CI → Build Node | gRPC / HTTP | 2375 (TLS) | mTLS 双向认证 |
| Build Node → Harbor | HTTPS | 443 | Basic Auth / Robot Account |
| Harbor → Worker | HTTPS | 443 | docker pull 凭证 |
| Swarm Manager → Worker | HTTP | 2377 | Swarm 加密 Gossip |
| Worker → PostgreSQL | TCP | 5432 | TLS + 密码认证 |
| Worker → Redis Sentinel | TCP | 26379 | 密码 + TLS |
| Worker → NFS | NFSv4 | 2049 | Kerberos / IP ACL |
| 监控 Agent → Prometheus | HTTP | 9100/9090 | 内网 |
| 用户 → LB → Swarm | HTTPS | 443 | TLS |

---

## 2. CI 流水线设计

### 2.1 完整 CI/CD 流程

```mermaid
sequenceDiagram
    participant Dev as 开发者
    participant Git as GitHub/GitLab
    participant CM as CI Manager
    participant BN as Build Node
    participant Har as Harbor
    participant Trv as Trivy
    participant MG as Swarm Manager
    participant WN as Worker Nodes

    Dev->>Git: git push (feature/xxx)
    Git->>CM: Webhook push event

    CM->>CM: 解析 .opsplatform-ci.yml
    CM->>CM: 分配 Build Node (least-loaded)

    critical 并行Stage
        CM->>BN: Stage 1: 代码检查
        BN->>BN: ruff / mypy / vue-tsc --noEmit
        BN-->>CM: pass/fail
    end

    critical Stage 2: 单元测试
        BN->>BN: pytest / vitest
        BN->>BN: coverage report
        BN-->>CM: pass/fail
    end

    critical Stage 3: 构建镜像
        BN->>BN: docker buildx bake → 并行构建
        Note over BN: backend + frontend + compile-images
        BN->>Har: docker push (CI tag)
    end

    critical Stage 4: 镜像扫描
        Har->>Trv: Trivy 自动扫描 (Harbor webhook)
        Trv-->>Har: 扫描报告 (CRITICAL/HIGH)
        alt 严重漏洞
            Har->>CM: 阻断 Webhook
            CM-->>Git: PR Check: FAIL
        else 安全通过
            Har->>Har: 签名 + 打生产标签
        end
    end

    critical Stage 5: 部署到测试环境
        CM->>MG: POST /deploy (test, tag)
        MG->>WN: docker service update
        WN-->>MG: rolling update ok
        MG-->>CM: deployed
    end

    critical Stage 6: 集成测试
        CM->>WN: smoke-test / health-check
        WN-->>CM: all green
        CM->>Har: promote: tag v1.2.3
        CM-->>Git: PR Check: PASS
    end
```

### 2.2 CI 配置文件（`.opsplatform-ci.yml`）

```yaml
version: "1.0"

pipeline:
  name: opsplatform-ci
  parallel_stages: false

stages:
  - name: lint
    image: python:3.12-slim
    workspace: backend/
    commands:
      - pip install --no-cache-dir -r requirements.txt
      - pip install ruff mypy
      - ruff check app/
      - mypy app/

  - name: frontend-lint
    image: node:20-alpine
    workspace: frontend/
    commands:
      - npm ci
      - npx vue-tsc --noEmit
      - npm run lint

  - name: test
    image: python:3.12-slim
    workspace: backend/
    services:
      - postgres:16-alpine
      - redis:7-alpine
    commands:
      - pip install -r requirements.txt
      - pip install pytest pytest-cov
      - pytest tests/ --cov=app/ --cov-report=term

  - name: frontend-build-test
    image: node:20-alpine
    workspace: frontend/
    commands:
      - npm ci
      - npm run build  # 验证构建不报错

  - name: docker-build
    driver: docker-buildx
    bake: true
    targets:
      - name: backend
        context: ./backend
        dockerfile: Dockerfile
        tags:
          - "${REGISTRY}/opsplatform-backend:ci-${CI_COMMIT_SHORT_SHA}"
          - "${REGISTRY}/opsplatform-backend:latest"

      - name: frontend
        context: ./frontend
        dockerfile: Dockerfile
        tags:
          - "${REGISTRY}/opsplatform-frontend:ci-${CI_COMMIT_SHORT_SHA}"
          - "${REGISTRY}/opsplatform-frontend:latest"

    build_args:
      USE_CN_MIRROR: "${USE_CN_MIRROR:-0}"
      PIP_INDEX: "${PIP_INDEX:-https://pypi.org/simple}"
      NPM_REGISTRY: "${NPM_REGISTRY:-https://registry.npmjs.org}"

  - name: security-scan
    image: aquasec/trivy:latest
    commands:
      - trivy image --severity CRITICAL,HIGH --exit-code 1 \
          "${REGISTRY}/opsplatform-backend:ci-${CI_COMMIT_SHORT_SHA}"
      - trivy image --severity CRITICAL,HIGH --exit-code 1 \
          "${REGISTRY}/opsplatform-frontend:ci-${CI_COMMIT_SHORT_SHA}"
    when:
      - stage: docker-build
        outcome: success

  - name: deploy-test
    image: docker:27
    commands:
      - docker stack deploy -c docker-compose.swarm.yml opsplatform-test --with-registry-auth
    when:
      - branch: main
      - stage: security-scan
        outcome: success

  - name: integration-test
    image: curlimages/curl:latest
    commands:
      - curl -fsS http://test-opsplatform/health
      - curl -fsS http://test-opsplatform/api/v1/auth/csrf
    when:
      - stage: deploy-test
        outcome: success
```

### 2.3 多节点并行构建策略

```mermaid
flowchart LR
    CM["CI Manager"] --> Q{"构建队列"}

    Q -->|Node 1| B1["Build Node 1\nbackend build\nfrontend build"]
    Q -->|Node 2| B2["Build Node 2\nsecurity scan x 2\nsmoke test"]
    Q -->|Node 3| B3["Build Node 3\n(备用/高性能任务)"]

    B1 --> C["并行 Bake\nbackend: 依赖层缓存\nfrontend: npm ci"]
    C -->|成功| H1["Push to Harbor"]
    C -->|失败| F["通知 PR"]

    H1 --> H2["Harbor Webhook\n→ Trivy 异步扫描"]
    H2 -->|score < critical| H3["Cosign 签名\n+ 打 stable 标签"]
    H2 -->|critical vulns| B1 -->|阻断| F
```

| 策略 | 说明 |
|------|------|
| **least-loaded 调度** | CI Manager 追踪各 Build Node 的实时负载（running containers、CPU、内存），新任务分配到负载最低的节点 |
| **构建缓存协同** | Build Node 共享 registry 缓存：`docker buildx build --cache-to type=registry,ref=... --cache-from type=registry,ref=...`，构建节点间无需共享本地层缓存 |
| **并行粒度** | backend 和 frontend 构建在**同一节点**并行（docker buildx bake）；lint 和 test 在不同**节点**并行（stage 级并行） |
| **资源隔离** | 每个构建在独立容器内执行，限制 CPU/内存（`cpus: 4, memory: 8g`），防止单任务占满节点 |

### 2.4 镜像分发机制

```mermaid
flowchart TB
    subgraph Build["构建"]
        BN["Build Node"]
        BB["docker buildx build\n--cache-from=type=registry"]
    end

    subgraph Harbor["Harbor 私有仓库"]
        P1["project/opsplatform/\n  backend:ci-a1b2c3d\n  frontend:ci-a1b2c3d"]
        P2["project/opsplatform/\n  backend:latest\n  frontend:latest"]
        P3["project/opsplatform/\n  backend:v1.2.3\n  frontend:v1.2.3"]
        SIG["📜 Cosign Signature\n  + SBOM (CycloneDX)"]
        SCAN["🔍 Trivy DB\n  漏洞库定期更新"]

        P1 -->|自动 promote| P2
        P2 -->|manual/git-tag| P3
        P1 --> SCAN
        SCAN -->|pass| SIG
        SIG --> P2
    end

    subgraph Replication["跨机房同步"]
        R1["Harbor 节点 A\n(主)"]
        R2["Harbor 节点 B\n(备)"]
        R1 ---|P2P 复制| R2
    end

    subgraph Deploy["运行时拉取"]
        W1["Worker Node 1"]
        W2["Worker Node 2"]
        W3["Worker Node 3"]
    end

    Build -->|docker push| P1
    R1 --> W1
    R1 --> W2
    R2 --> W3
```

**镜像命名规范：**

| Tag 类型 | 格式 | 示例 | 保留策略 |
|----------|------|------|----------|
| CI 构建 | `ci-{commit_sha}` | `ci-a1b2c3d` | 保留 7 天，定时清理 |
| Latest | `latest` | `latest` | 始终指向最近成功 CI |
| 语义版本 | `v{major}.{minor}.{patch}` | `v1.2.3` | 永久保留 |
| 测试环境 | `test-{branch}` | `test-feature-xxx` | 保留至分支删除 |

---

## 3. Docker 编排策略

### 3.1 Docker Swarm 方案

采用 Docker Swarm（而非 Kubernetes）以保持与现有 docker-compose.yml 最大的兼容性，降低迁移成本。

```yaml
# docker-compose.swarm.yml
version: "3.8"

name: opsplatform-swarm

x-logging: &default-logging
  driver: "json-file"
  options:
    max-size: "10m"
    max-file: "3"

x-deploy: &default-deploy
  replicas: 1
  update_config:
    parallelism: 1
    delay: 10s
    order: start-first
  rollback_config:
    parallelism: 1
    delay: 5s
    order: stop-first
  restart_policy:
    condition: any
    delay: 5s
  resources:
    limits:
      cpus: "2"
      memory: 2g
    reservations:
      cpus: "0.5"
      memory: 512M

services:
  postgres:
    image: postgres:16-alpine
    hostname: postgres
    volumes:
      - pg_data:/var/lib/postgresql/data
    environment:
      POSTGRES_USER: ${POSTGRES_USER:-opsplatform}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:?required}
      POSTGRES_DB: ${POSTGRES_DB:-opsplatform}
    logging: *default-logging
    networks:
      - ops_backend
    deploy:
      replicas: 1
      placement:
        constraints:
          - node.labels.role == database
      resources:
        limits:
          cpus: "4"
          memory: 8g
        reservations:
          cpus: "2"
          memory: 4g

  redis-sentinel:
    image: redis:7-alpine
    hostname: redis-sentinel
    volumes:
      - ./redis-sentinel.conf:/etc/redis/sentinel.conf
    command: ["redis-sentinel", "/etc/redis/sentinel.conf"]
    logging: *default-logging
    networks:
      - ops_backend
    deploy:
      replicas: 3
      placement:
        constraints:
          - node.labels.role == redis
      resources:
        limits:
          cpus: "1"
          memory: 1g

  redis:
    image: redis:7-alpine
    hostname: "redis-{{.Task.Slot}}"
    volumes:
      - redis_data:/data
      - ./redis.conf:/etc/redis/redis.conf
    command: ["redis-server", "/etc/redis/redis.conf"]
    logging: *default-logging
    networks:
      - ops_backend
    deploy:
      replicas: 3
      placement:
        constraints:
          - node.labels.role == redis
      resources:
        limits:
          cpus: "2"
          memory: 4g

  backend:
    image: ${OPS_BACKEND_IMAGE:-opsplatform-backend:latest}
    hostname: "backend-{{.Task.Slot}}"
    environment:
      DATABASE_URL: postgresql+psycopg2://${POSTGRES_USER}:${POSTGRES_PASSWORD}@postgres:5432/${POSTGRES_DB}
      REDIS_URL: redis://:${REDIS_PASSWORD}@redis-sentinel:26379/0
      CELERY_BROKER_URL: redis://:${REDIS_PASSWORD}@redis-sentinel:26379/1
      CELERY_RESULT_BACKEND: redis://:${REDIS_PASSWORD}@redis-sentinel:26379/2
      UVICORN_WORKERS: ${UVICORN_WORKERS:-2}
      APP_ENV: production
      DOCKER_GID: ${DOCKER_GID:-999}
      CELERY_DEPLOY_HOST_DIR: ${CELERY_DEPLOY_HOST_DIR:-}
      CELERY_DEPLOY_PROJECT_DIR: ${CELERY_DEPLOY_PROJECT_DIR:-/app/deploy}
    volumes:
      - backend_data:/app/data
      - ${DOCKER_SOCKET_HOST_PATH:-/var/run/docker.sock}:/var/run/docker.sock
    group_add:
      - ${DOCKER_GID:-999}
    logging: *default-logging
    networks:
      - ops_backend
      - ops_public
    depends_on:
      - postgres
      - redis-sentinel
    deploy:
      <<: *default-deploy
      replicas: 3
      placement:
        constraints:
          - node.labels.role == worker
        preferences:
          - spread: node.id
      labels:
        - "traefik.enable=true"
        - "traefik.http.services.backend.loadbalancer.sticky.cookie=true"
        - "traefik.http.services.backend.loadbalancer.sticky.cookie.name=ops_backend"
        - "traefik.http.routers.backend.rule=PathPrefix(`/api`) || PathPrefix(`/health`)"
        - "traefik.http.routers.backend.entrypoints=web"
      resources:
        limits:
          cpus: "4"
          memory: 4g
        reservations:
          cpus: "1"
          memory: 1g

  celery-worker:
    image: ${OPS_BACKEND_IMAGE:-opsplatform-backend:latest}
    hostname: "celery-{{.Task.Slot}}"
    environment:
      DATABASE_URL: postgresql+psycopg2://${POSTGRES_USER}:${POSTGRES_PASSWORD}@postgres:5432/${POSTGRES_DB}
      REDIS_URL: redis://:${REDIS_PASSWORD}@redis-sentinel:26379/0
      CELERY_BROKER_URL: redis://:${REDIS_PASSWORD}@redis-sentinel:26379/1
      CELERY_RESULT_BACKEND: redis://:${REDIS_PASSWORD}@redis-sentinel:26379/2
      DOCKER_GID: ${DOCKER_GID:-999}
    volumes:
      - backend_data:/app/data
      - ${DOCKER_SOCKET_HOST_PATH:-/var/run/docker.sock}:/var/run/docker.sock
    group_add:
      - ${DOCKER_GID:-999}
    logging: *default-logging
    networks:
      - ops_backend
    depends_on:
      - backend
    command: ["/app/scripts/celery-worker-entrypoint.sh"]
    deploy:
      <<: *default-deploy
      replicas: 6
      placement:
        constraints:
          - node.labels.role == worker
        preferences:
          - spread: node.id
      resources:
        limits:
          cpus: "4"
          memory: 4g
        reservations:
          cpus: "1"
          memory: 1g

  frontend:
    image: ${OPS_FRONTEND_IMAGE:-opsplatform-frontend:latest}
    hostname: "frontend-{{.Task.Slot}}"
    logging: *default-logging
    networks:
      - ops_public
      - ops_backend
    depends_on:
      - backend
    deploy:
      <<: *default-deploy
      replicas: 2
      placement:
        constraints:
          - node.labels.role == worker
        preferences:
          - spread: node.id
      labels:
        - "traefik.enable=true"
        - "traefik.http.services.frontend.loadbalancer.sticky.cookie=true"
        - "traefik.http.routers.frontend.rule=PathPrefix(`/`)"
        - "traefik.http.routers.frontend.entrypoints=web"
      resources:
        limits:
          cpus: "1"
          memory: 512m
        reservations:
          cpus: "0.5"
          memory: 256m

  traefik:
    image: traefik:v3.1
    hostname: traefik
    command:
      - "--providers.swarm=true"
      - "--providers.swarm.exposedbydefault=false"
      - "--entrypoints.web.address=:80"
      - "--entrypoints.websecure.address=:443"
      - "--certificatesresolvers.letsencrypt.acme.tlschallenge=true"
      - "--certificatesresolvers.letsencrypt.acme.email=${LETSENCRYPT_EMAIL}"
      - "--certificatesresolvers.letsencrypt.acme.storage=/data/acme.json"
    ports:
      - target: 80
        published: 80
        protocol: tcp
        mode: host
      - target: 443
        published: 443
        protocol: tcp
        mode: host
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock:ro
      - traefik_data:/data
    logging: *default-logging
    networks:
      - ops_public
    deploy:
      placement:
        constraints:
          - node.labels.role == proxy
      resources:
        limits:
          cpus: "2"
          memory: 1g

volumes:
  pg_data:
    driver: local
  redis_data:
    driver: local
  backend_data:
    driver: local
    driver_opts:
      type: nfs
      o: addr=${NFS_SERVER},nolock,soft,rw
      device: ":/data/opsplatform/backend_data"
  traefik_data:
    driver: local

networks:
  ops_backend:
    driver: overlay
    attachable: true
  ops_public:
    driver: overlay
    attachable: true
```

### 3.2 Swarm 集群初始化

```bash
# Manager 节点初始化
docker swarm init --advertise-addr 10.10.2.20

# Worker 节点加入
docker swarm join --token SWMTKN-1-xxxxx 10.10.2.20:2377

# 节点标签
docker node update --label-add role=worker node1
docker node update --label-add role=worker node2
docker node update --label-add role=worker node3
docker node update --label-add role=proxy node-lb
docker node update --label-add role=database node-db
docker node update --label-add role=redis node-db

# 部署 stack
docker stack deploy -c docker-compose.swarm.yml opsplatform
```

### 3.3 服务发现与负载均衡

| 层级 | 方案 | 说明 |
|------|------|------|
| **L7 入口** | Traefik (Swarm 集成) | 自动发现 Swarm 服务、自动 Let's Encrypt、sticky session（Cookie: `ops_backend`） |
| **服务间发现** | Swarm DNSRR | `backend` 服务名可被 `frontend` 和 `celery` 通过 DNS 发现；Docker Swarm 内置 DNS 轮询 |
| **内部路由** | Swarm Overlay 网络 | `ops_backend`、`ops_public` 两个 overlay 网络隔离前后端 |
| **Sticky Session** | Traefik + Cookie | WebSocket 终端需要在同一 backend 实例保持会话 |

**Traefik 路由规则：**

| 路径 | 目标服务 | Sticky |
|------|----------|--------|
| `/` | frontend | 是 |
| `/api/*` | backend | 是（WebSocket 终端） |
| `/api/v1/terminal/ws/*` | backend | 是（必须 keep 同一实例） |
| `/health` | backend | 否 |

### 3.4 数据卷共享方案

```mermaid
flowchart TB
    subgraph NFS["NFS Server (HA: DRBD + Pacemaker)"]
        D1["📁 /data/opsplatform/\n  ├── backend_data/\n  │   ├── builds/workspace/\n  │   ├── ssh_known_hosts\n  │   ├── system_config.json\n  │   └── branding/\n  └── traefik_data/"]
    end

    subgraph S3["对象存储 (MinIO / 阿里云 OSS)"]
        B1["Bucket: ops-platform-videos\n  终端会话录像 (90d 自动清理)"]
        B2["Bucket: ops-platform-builds\n  历史构建产物 (30d)"]
    end

    subgraph Nodes["Swarm Worker Nodes"]
        W1["Worker 1\nbind mount NFS → /app/data"]
        W2["Worker 2\nbind mount NFS → /app/data"]
        W3["Worker 3\nbind mount NFS → /app/data"]
    end

    W1 -->|NFSv4 2049| D1
    W2 -->|NFSv4 2049| D1
    W3 -->|NFSv4 2049| D1

    W1 -->|S3 SDK| B1
    W2 -->|S3 SDK| B1
    W3 -->|S3 SDK| B1

    W1 -->|S3 SDK| B2
```

| 数据类型 | 当前存储 | 多节点方案 | 迁移方式 |
|----------|----------|------------|----------|
| PostgreSQL 数据 | `postgres_data` 卷 | 外部 PostgreSQL 主从（Terraform 部署 RDS / 自建 PG） | 迁出容器，使用 external database |
| Redis 数据 | `redis_data` 卷 | Redis Sentinel 3 节点 + 持久化 AOF | 迁出容器，Sentinel 独立部署 |
| 构建 Workspace | `backend_data/builds/` | NFS 共享挂载 | backend_data → NFS driver |
| SSH known_hosts | `backend_data/ssh_known_hosts` | NFS 共享 | 同一文件，所有节点读取 |
| system_config.json | `backend_data/system_config.json` | NFS 共享 | 同一文件，只写单点 |
| 会话录像 | `terminal_session_records.transcript` | 对象存储（DB 存元数据，body 存 S3） | 后端新增 S3 adapter，自动迁移 |
| 构建产物 | `backend_data/builds/` | 对象存储（可选） | 后端定时上传至 S3/MinIO |

### 3.5 日志与监控

```mermaid
flowchart TB
    subgraph Nodes["Swarm 节点"]
        W1["Worker 1\njson-file → Fluentd"]
        W2["Worker 2\njson-file → Fluentd"]
        W3["Worker 3\njson-file → Fluentd"]
    end

    subgraph Logging["日志平面"]
        FD["Fluentd Aggregator x 2\n(Host network)"]
        LK["Loki\n(Grafana 栈)"]
    end

    subgraph Metrics["指标平面"]
        ND["node_exporter:9100"]
        CD["cadvisor:8080"]
        PM["Prometheus\n(Service Discovery: Swarm)"]
    end

    subgraph Alert["告警"]
        AM["AlertManager"]
        WH["企业微信 Webhook"]
        EM["Email"]
    end

    subgraph GUI["可视化"]
        GF["Grafana\nDashboard"]
    end

    W1 -->|旋转的 json-file| FD
    W2 -->|旋转的 json-file| FD
    W3 -->|旋转的 json-file| FD
    FD -->|push| LK
    ND -->|scrape 30s| PM
    CD -->|scrape 30s| PM
    PM --> AM
    AM --> WH
    AM --> EM
    PM --> GF
    LK --> GF
```

**Docker 日志驱动切换至 Fluentd：**

```yaml
# docker-compose.swarm.yml
x-logging: &fluentd-logging
  driver: "fluentd"
  options:
    fluentd-address: "10.10.2.100:24224"
    tag: "docker.{{.Name}}.{{.TaskID}}"
```

| 监控指标 | 来源 | 关键面板 |
|----------|------|----------|
| 节点 CPU/内存/磁盘 | node_exporter | 资源使用率 Top N |
| 容器资源 | cadvisor | 单容器 CPU 突刺、OOM |
| Swarm 服务状态 | docker API (prometheus swarm exporter) | 副本数/期望比值 |
| API 延迟/P99 | backend (FastAPI Prometheus 中间件) | 各路由响应时间 |
| Celery 队列长度 | Redis exporter | Broker 未消费任务数 |
| DB 连接数 | postgres_exporter | 活跃连接、死锁 |
| 构建成功率 | CI Manager metrics | 构建失败率趋势 |

---

## 4. 节点资源管理

### 4.1 构建/运行节点注册与发现

```mermaid
flowchart TB
    subgraph Bootstrap["节点注册流程"]
        N["新裸机/VM 加入"] -->|1. 执行加入脚本| A["agent-register.sh"]
        A -->|2. curl POST /api/v1/nodes/register| API["OpsPlatform Backend\n(新增 Node API)"]
        API -->|3. 写入| DB[(PostgreSQL\ncluster_nodes 表)]
        API -->|4. 生成| T["Node Token (JWT)"]
        T -->|5. 返回| N
        N -->|6. 注册成功, 定期心跳| API
    end

    subgraph Heartbeat["健康检查"]
        N -->|每 30s POST /api/v1/nodes/heartbeat| API
        API -->|更新 last_seen + status| DB
        ALT["如果 90s 无心跳"]
        API -->|标记节点为 unhealthy| DB
        API -->|触达集群缩容/告警| AM["AlertManager"]
    end
```

**新增 API 路由：**

| 方法 | 路由 | 功能 | 权限 |
|------|------|------|------|
| POST | `/api/v1/nodes/register` | 节点注册，返回 Node Token | 预共享注册密钥 |
| POST | `/api/v1/nodes/heartbeat` | 节点心跳（负载、容器数、磁盘） | Node Token |
| GET | `/api/v1/nodes` | 节点列表 | `system:admin` |
| GET | `/api/v1/nodes/{id}` | 节点详情 | `system:admin` |
| DELETE | `/api/v1/nodes/{id}` | 移除节点 | `system:admin` |
| POST | `/api/v1/nodes/{id}/drain` | 排空节点（迁移任务） | `system:admin` |

**数据模型变更：**

```python
# backend/app/models/cluster_node.py
class ClusterNode(Base):
    __tablename__ = "cluster_nodes"

    id: Mapped[int] = mapped_column(primary_key=True)
    node_id: Mapped[str] = mapped_column(  # Swarm 节点 ID 或主机名
        String(128), unique=True, index=True
    )
    role: Mapped[str] = mapped_column(  # "manager" | "worker" | "builder"
        String(32), default="worker"
    )
    labels: Mapped[dict] = mapped_column(JSONB, default=dict)
    ip_address: Mapped[str] = mapped_column(String(45))
    docker_version: Mapped[str] = mapped_column(String(64), nullable=True)
    total_cpus: Mapped[float] = mapped_column(Float, default=0)
    total_memory_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    used_cpus: Mapped[float] = mapped_column(Float, default=0)
    used_memory_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    running_containers: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(  # "active" | "unhealthy" | "drained" | "removed"
        String(32), default="active"
    )
    token_hash: Mapped[str] = mapped_column(String(128))
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=func.now()
    )
    registered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
```

### 4.2 任务调度策略

**Celery 任务 → Worker 节点调度：**

```mermaid
flowchart LR
    C["Celery Beat / API Trigger"] -->|任务入队| R["Redis Broker\n(ops:celery: tasks)"]
    R --> Q{"Route to Node?"}

    Q -->|by queue| Q1["queue:celery.node1\nqueue:celery.node2\nqueue:celery.node3"]
    Q1 --> W1["Worker Node 1\ncelery -Q node1"]
    Q1 --> W2["Worker Node 2\ncelery -Q node2"]
    Q1 --> W3["Worker Node 3\ncelery -Q node3"]

    Q -->|by routing_key| Q2["(备用) 全局队列"]
    Q2 --> W["所有 Worker 竞争消费"]
```

| 调度策略 | 适用场景 | 实现 |
|----------|----------|------|
| **节点亲和性** | 需要特定硬件（GPU、高速磁盘） | Celery queue 绑定节点标签 |
| **least-loaded** | 通用计算任务 | 后端根据 `ClusterNode.used_cpus` 比率选择节点，投递到对应 queue |
| **全局竞争** | 高吞吐、无状态任务 | 所有 Worker 监听同一 `celery` 队列 |
| **手动指定** | 调试/排障 | API 参数 `node_id` → 投递到 `queue:celery.{node_id}` |

**后端调度逻辑（新增 `node_scheduler.py`）：**

```python
# backend/app/services/node_scheduler.py

def select_build_node(db: Session) -> ClusterNode | None:
    """Select the least-loaded active builder node."""
    nodes = (
        db.query(ClusterNode)
        .filter(
            ClusterNode.role == "builder",
            ClusterNode.status == "active",
            ClusterNode.last_seen_at >= func.now() - timedelta(seconds=90),
        )
        .all()
    )
    if not nodes:
        return None
    # 按 CPU 使用率升序排列
    nodes.sort(key=lambda n: n.used_cpus / n.total_cpus if n.total_cpus > 0 else 1.0)
    return nodes[0]


def dispatch_celery_task_to_node(
    db: Session, task_name: str, task_args: tuple, node_id: str | None = None
) -> str:
    """Dispatch a Celery task to a specific node via queue routing."""
    if node_id:
        queue = f"celery.{node_id}"
    else:
        node = select_build_node(db)
        if not node:
            queue = "celery"  # fallback to global
        else:
            queue = f"celery.{node.node_id}"

    task = celery_app.signature(task_name, args=task_args, queue=queue)
    return task.delay().id
```

### 4.3 节点健康检查与故障恢复

| 机制 | 实现 | 动作 |
|------|------|------|
| **Swarm 自愈** | Docker Swarm 内置 | 容器异常退出自动重启；节点掉线自动迁移任务到健康节点 |
| **心跳超时** | 后端每 30s 检查 `ClusterNode.last_seen_at` | 90s 无心跳 → status = `unhealthy` → 触发告警 |
| **Celery worker 监控** | celery-flower / Prometheus | worker 断开 → 通知管理员 |
| **自动 Drain** | 节点标记为 `drained` | `docker node update --availability drain`，容器迁移 |
| **节点替换** | 注册新节点，自动 join swarm | 新节点自动加入调度池 |

**节点故障恢复流程：**

```mermaid
sequenceDiagram
    participant N as Node (worker-2)
    participant MG as Swarm Manager
    participant API as OpsPlatform API
    participant AM as Alert

    N->>MG: 网络断开
    MG->>MG: 检测 Node Down (>30s)
    MG->>MG: 自动将容器 reschedule 到健康节点
    API->>MG: 轮询 node ls → worker-2 状态 Down
    API->>API: 更新 cluster_nodes → status=unhealthy
    API->>AM: 🔴 告警: 节点 worker-2 离线
    AM->>AM: 通知运维

    Note over N: 运维修复节点
    N->>MG: docker swarm join (重新加入)
    API->>N: 恢复心跳
    API->>AM: 🟢 恢复: 节点 worker-2 在线
```

---

## 5. 安全考量

### 5.1 docker.sock 暴露风险与缓解

| 风险 | 说明 | 缓解措施 |
|------|------|----------|
| 容器逃逸 | 攻击者通过 backend 获取 docker.sock 控制宿主机 | ❌ 完全移除 docker.sock 多节点架构 |
| 构建容器越权 | 编译容器 `ops-compile-*` 亦可访问 docker.sock | ✅ 编译容器不挂载 docker.sock；仅 backend/celery 需要 |

**多节点架构下的 docker.sock 策略：**

```
单节点:    backend + celery 挂载宿主机 docker.sock (高风险)

多节点:    ┌─────────────────────────────────────────────┐
           │  Worker 节点: 不挂载 docker.sock            │
           │  所有 Docker 操作 → Docker API over TCP/TLS │
           │  Swarm 自带 API 管理                        │
           └─────────────────────────────────────────────┘
```

**后端 Docker API 客户端改造：**

```python
# backend/app/services/docker_client.py
import docker
from docker import DockerClient

_client: DockerClient | None = None

SWARM_DOCKER_HOST = os.getenv("DOCKER_HOST", "tcp://10.10.2.20:2376")
DOCKER_TLS_VERIFY = os.getenv("DOCKER_TLS_VERIFY", "1")


def get_docker_client() -> DockerClient:
    global _client
    if _client is None:
        if os.getenv("DOCKER_HOST"):
            _client = docker.DockerClient(
                base_url=SWARM_DOCKER_HOST,
                tls=(
                    docker.tls.TLSConfig(
                        client_cert=("/certs/cert.pem", "/certs/key.pem"),
                        ca_cert="/certs/ca.pem",
                        verify=True,
                    )
                    if DOCKER_TLS_VERIFY == "1"
                    else None
                ),
            )
        else:
            _client = docker.from_env()  # 兼容单节点 fallback
    return _client
```

**Celery scale 在 Swarm 上的适配（替代 docker compose scale）：**

```python
# backend/app/services/swarm_service.py

def scale_service(service_name: str, replicas: int, project: str = "opsplatform") -> None:
    """Scale a Swarm service by name."""
    client = get_docker_client()
    service = client.services.get(f"{project}_{service_name}")
    service.scale(replicas)


def deploy_stack(compose_file: str, project: str) -> None:
    """Replace docker compose up -d with docker stack deploy."""
    import subprocess
    subprocess.run(
        ["docker", "stack", "deploy", "-c", compose_file, project, "--with-registry-auth"],
        check=True,
    )
```

### 5.2 镜像签名与扫描

```mermaid
flowchart LR
    subgraph Build["CI 构建"]
        B["docker build"]
        P["docker push to Harbor"]
    end

    subgraph Harbor["Harbor"]
        I["镜像存储"]
        W["Webhook → Trivy"]
        S["扫描结果"]
        SN["Cosign 签名"]
        RI["不可变 tag 策略"]
    end

    subgraph Policy["安全策略"]
        C["镜像策略:\n✅ 已扫描 ✅ 已签名\n✅ 无 Critical 漏洞\n✅ 不可变 tag"]
    end

    subgraph Deploy["运行时"]
        D["docker stack deploy\n--with-registry-auth"]
        V["Cosign 验签\n(Deploy 前校验)"]
    end

    B --> P
    P --> I
    I --> W
    W --> S
    S -->|pass| SN
    SN --> RI
    RI --> C
    C --> D
    C --> V
```

**Harbor 配置策略：**

| 策略 | 配置 | 违规动作 |
|------|------|----------|
| 漏洞过滤 | `severity >= HIGH` 禁止拉取 | 阻止 pull |
| 签名校验 | 必须经过 Cosign 签名 | 阻止 pull |
| 不可变 tag | `latest`, `v*` 不可覆盖 | 阻止 push |
| 仓库白名单 | 仅允许 `opsplatform/*` 项目 | 阻止 push 到其他项目 |

**Cosign 集成：**

```bash
# CI Manager 上配置 Cosign 私钥
cosign generate-key-pair

# CI 构建完成后签名
cosign sign --key cosign.key \
  --annotations "commit=$CI_COMMIT_SHA" \
  --annotations "pipeline=$CI_PIPELINE_ID" \
  "${REGISTRY}/opsplatform-backend:ci-${CI_COMMIT_SHORT_SHA}"

# 部署前验签
cosign verify --key cosign.pub "${REGISTRY}/opsplatform-backend:latest"
```

### 5.3 节点间通信加密

| 通信链路 | 加密方案 | 证书管理 |
|----------|----------|----------|
| Swarm Management | Swarm 内置 TLS + Gossip 加密 | Docker Swarm 自签发 CA |
| Worker ↔ Harbor | HTTPS (TLS 1.3) | Harbor 签发证书 / Let's Encrypt |
| Worker ↔ PostgreSQL | TLS | PostgreSQL 证书 / RDS SSL |
| Worker ↔ Redis Sentinel | TLS + AUTH | Redis 证书 + requirepass |
| CI Manager ↔ Build Node | mTLS (2375) | 自建 CA，每节点签发 |
| NFS | NFSv4 + Kerberos / IPsec | Kerberos KDC / 预共享密钥 |
| OpsPlatform API ↔ Node | JWT (Node Token) | HS256 / RS256 |

**Docker daemon TLS 配置：**

```bash
# CA 证书目录（每节点一致）
/etc/docker/certs.d/
└── 10.10.1.5:443/
    ├── ca.crt                 # Harbor CA 证书
    └── client.cert, client.key  # 客户端证书（机器人账户）

# Docker daemon 配置 /etc/docker/daemon.json
{
  "tlsverify": true,
  "tlscacert": "/etc/docker/ca.pem",
  "tlscert": "/etc/docker/server-cert.pem",
  "tlskey": "/etc/docker/server-key.pem",
  "hosts": ["tcp://0.0.0.0:2376", "unix:///var/run/docker.sock"]
}
```

### 5.4 凭据管理

| 凭据类型 | 存储方式 | 轮转策略 |
|----------|----------|----------|
| Harbor Robot 账号 | Docker 配置 `/root/.docker/config.json` (mounted) | CI Manager 定期更新 token |
| Swarm Join Token | OpsPlatform cluster_nodes 表（AES 加密） | 节点退出后立即轮转 |
| DB 密码 | Docker Secrets 或 Vault Agent | 每 90 天轮转 |
| Redis 密码 | Docker Secrets | 每 90 天轮转 |
| Node Token | JWT，内嵌节点 ID + 角色 | 每次节点重注册刷新 |
| Cosign 私钥 | Vault / KMS | 每年轮转 |
| 镜像拉取凭证 | `docker service create --with-registry-auth` | 自动继承节点 docker login |

**Docker Swarm Secrets 集成：**

```yaml
# docker-compose.swarm.yml 中 backend 部分
secrets:
  db_password:
    external: true
    name: opsplatform_db_password_v1
  redis_password:
    external: true
    name: opsplatform_redis_password_v1

services:
  backend:
    secrets:
      - db_password
      - redis_password
    environment:
      POSTGRES_PASSWORD_FILE: /run/secrets/db_password
      REDIS_PASSWORD_FILE: /run/secrets/redis_password
```

---

## 6. 新增后端 API 与数据模型

### 6.1 新增 API 路由 (`/api/v1/cluster`)

| 方法 | 路由 | 功能 | 权限 | 请求体/参数 |
|------|------|------|------|-------------|
| POST | `/api/v1/cluster/nodes/register` | 节点注册 | `register-key` (Header) | `{ node_id, role, labels, ip, docker_version, spec }` |
| POST | `/api/v1/cluster/nodes/heartbeat` | 节点心跳 | Node Token | `{ cpu_used, mem_used, containers_running }` |
| GET | `/api/v1/cluster/nodes` | 节点列表 | `system:admin` | `?status=active&role=worker` |
| GET | `/api/v1/cluster/nodes/{id}` | 节点详情 | `system:admin` | — |
| PATCH | `/api/v1/cluster/nodes/{id}` | 更新节点（标签/角色） | `system:admin` | `{ labels, role }` |
| DELETE | `/api/v1/cluster/nodes/{id}` | 移除节点 | `system:admin` | — |
| POST | `/api/v1/cluster/nodes/{id}/drain` | 排空节点 | `system:admin` | — |
| GET | `/api/v1/cluster/nodes/{id}/history` | 节点状态变更历史 | `system:admin` | — |

| 方法 | 路由 | 功能 | 权限 |
|------|------|------|------|
| GET | `/api/v1/cluster/services` | Swarm 服务列表/状态 | `system:admin` |
| POST | `/api/v1/cluster/services/{name}/scale` | 扩缩容服务 | `system:admin` |
| POST | `/api/v1/cluster/deploy` | 触发 stack 部署 | `system:admin` |
| GET | `/api/v1/cluster/events` | 集群事件流（SSE） | `system:admin` |

### 6.2 新增数据模型

```sql
-- 1. cluster_nodes（已在上文 §4.1 定义）

-- 2. cluster_node_events（节点事件历史）
CREATE TABLE cluster_node_events (
    id            BIGSERIAL PRIMARY KEY,
    node_id       VARCHAR(128) NOT NULL REFERENCES cluster_nodes(node_id),
    event_type    VARCHAR(64) NOT NULL,  -- 'registered', 'heartbeat_timeout',
                                         -- 'drained', 'rejoined', 'removed'
    message       TEXT,
    metadata      JSONB DEFAULT '{}',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 3. deployment_records（部署记录）
CREATE TABLE deployment_records (
    id            BIGSERIAL PRIMARY KEY,
    project_name  VARCHAR(128) NOT NULL,
    stack_name    VARCHAR(128) NOT NULL,
    compose_file  TEXT,
    image_tag     VARCHAR(256),
    status        VARCHAR(32) DEFAULT 'pending',  -- pending, deploying, success, failed
    triggered_by  INTEGER REFERENCES users(id),
    log_url       TEXT,
    started_at    TIMESTAMPTZ,
    finished_at   TIMESTAMPTZ,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 4. build_tasks（CI 构建任务记录）
CREATE TABLE build_tasks (
    id            BIGSERIAL PRIMARY KEY,
    pipeline_id   VARCHAR(128) NOT NULL,   -- 关联 CI 流水线
    commit_sha    VARCHAR(64),
    branch        VARCHAR(256),
    task_type     VARCHAR(64),             -- 'lint', 'test', 'build', 'scan', 'deploy'
    status        VARCHAR(32) DEFAULT 'pending',
    assigned_node VARCHAR(128) REFERENCES cluster_nodes(node_id),
    log_url       TEXT,
    duration_ms   INTEGER,
    started_at    TIMESTAMPTZ,
    finished_at   TIMESTAMPTZ,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

### 6.3 Swarm Service 扩缩容（替换 Celery scale 逻辑）

```python
# backend/app/services/swarm_service.py
from fastapi import HTTPException
import docker


def __get_service_name(project: str, service: str) -> str:
    return f"{project}_{service}"


def scale_service(project: str, service: str, replicas: int) -> dict:
    client = get_docker_client()
    full_name = __get_service_name(project, service)
    try:
        svc = client.services.get(full_name)
    except docker.errors.NotFound:
        raise HTTPException(404, f"Service {full_name} not found")
    svc.scale(replicas)
    return {"service": full_name, "replicas": replicas, "status": "scaled"}


def get_stack_services(project: str) -> list[dict]:
    client = get_docker_client()
    services = client.services.list(
        filters={"label": f"com.docker.stack.namespace={project}"}
    )
    return [
        {
            "id": s.id,
            "name": s.name,
            "mode": s.attrs["Spec"]["Mode"],
            "replicas": s.attrs.get("ServiceStatus", {}).get("DesiredReplicas", 0),
            "running": s.attrs.get("ServiceStatus", {}).get("RunningReplicas", 0),
            "image": s.attrs["Spec"]["TaskTemplate"]["ContainerSpec"]["Image"],
            "updated_at": s.attrs.get("UpdatedAt"),
        }
        for s in services
    ]
```

### 6.4 前端新增页面（可选）

| 路由 | 页面 | 功能 |
|------|------|------|
| `/system/cluster` | 集群管理 | 节点列表、状态、标签、排空、移除 |
| `/system/cluster/nodes/{id}` | 节点详情 | 资源使用趋势、运行容器、事件时间线 |
| `/system/cluster/services` | 服务管理 | Swarm 服务列表、扩缩容、回滚 |
| `/system/cluster/deployments` | 部署历史 | 历史部署记录、回滚操作 |

---

## 7. 分阶段实施建议

### 阶段一：基础设施准备（2–3 周）

| 任务 | 产出 | 依赖 |
|------|------|------|
| 部署 Harbor 私有镜像仓库 | harbor.company.com:443 | DNS、证书、对象存储 |
| 搭建 Docker Swarm 3 节点测试集群 | swarm-test 集群 | Harbor |
| 部署 NFS Server + 共享 backend_data | /data/opsplatform/backend_data | 存储规划 |
| 搭建 CI Manager（GitLab Runner / Drone） | CI 就绪 | Harbor |
| 部署 PostgreSQL 主从 + Redis Sentinel | 外部数据库 | 云 RDS 或自建 |

### 阶段二：后端适配（2–3 周）

| 任务 | 涉及文件 | 说明 |
|------|----------|------|
| 新增 `ClusterNode` 模型 + 迁移 | `backend/app/models/cluster_node.py` | 数据表 cluster_nodes |
| 新增节点注册/心跳 API | `backend/app/api/v1/cluster.py` | 6 个新路由 |
| 新增 `SwarmService` 适配层 | `backend/app/services/swarm_service.py` | 替代 docker compose scale |
| 新增 `DockerClient` 远程连接 | `backend/app/services/docker_client.py` | tcp://swarm-manager:2376 TLS |
| Celery scale 路由适配为 Swarm API | `backend/app/services/node_scheduler.py` | 调度逻辑 |
| NFS 适配：确认所有写入 `/app/data` 的路径 | — | 验证并发写入 |
| 对象存储适配：录像 + 构建产物 | `backend/app/services/object_storage.py` | S3 SDK 集成 |

### 阶段三：CI 流水线搭建（1–2 周）

| 任务 | 产出 | 说明 |
|------|------|------|
| 编写 `.opsplatform-ci.yml` | CI 配置文件 | lint → test → build → scan → deploy |
| 配置 CI Manager + Build Node mTLS | 安全通道 | Docker 2376 TLS |
| 配置 Harbor Webhook → Trivy 扫描 | 自动镜像扫描 | Harbor 集成 |
| 配置 Cosign 签名 CI 步骤 | 镜像签名 | CI 构建签名 + 部署前验签 |
| 配置镜像自动 promote 策略 | CI tag → latest → version | Harbor retention 策略 |

### 阶段四：灰度迁移（2–3 周）

```mermaid
flowchart LR
    subgraph Phase1["并行运行"]
        OLD["旧单节点 Compose\nopsplatform-prod"]
        NEW["新 Swarm 集群\nopsplatform-swarm-test"]
    end

    subgraph Phase2["读流量切换"]
        OLD -->|只读| PG[(PostgreSQL)]
        NEW -->|读写| PG
    end

    subgraph Phase3["写流量切换"]
        OLD -->|停服| PG
        NEW -->|全量| PG
    end

    subgraph Phase4["旧集群下线"]
        OLD -->|销毁| GONE["📦 归档"]
    end
```

| 步骤 | 操作 | 回滚方案 |
|------|------|----------|
| 1. 新集群并行部署 | `docker stack deploy` 部署到 Swarm | 旧 Compose 不变 |
| 2. 后端只读测试 | 新集群 backend 连接同一 PG，仅处理读流量 | Nginx 切回旧集群 |
| 3. DNS/流量灰度 | LB 逐步加大新集群流量比例（20% → 50% → 100%） | 切换比例可回滚 |
| 4. 全量切换 | LB 100% 指向 Swarm 集群 | DNS 回切旧集群 IP |
| 5. 旧集群下线 | `docker compose down`，归档 volume | 保留 7 天再清理 |

### 迁移风险与对策

| 风险 | 可能性 | 影响 | 对策 |
|------|--------|------|------|
| 数据库连接池打满 | 中 | 服务不可用 | 逐步增加 backend replicas，配合 PgBouncer |
| NFS 性能瓶颈 | 中 | 构建速度下降 | NFS Server SSD + 10GbE；后端增加操作缓存 |
| Swarm DNS 缓存 | 低 | 服务发现延迟 | 使用 `endpoint_mode: dnsrr` + 短 TTL |
| docker.sock 迁移遗漏 | 低 | 编译容器失败 | 通过 `DOCKER_HOST` 环境变量透明切换 |
| CI 排队时间增加 | 中 | 开发者等待 | 增加 Build Node 数量 + 资源预留 |

---

## 8. 实施路线图甘特图

```mermaid
gantt
    title OpsPlatform 多节点 CI 架构实施路线
    dateFormat  YYYY-MM-DD
    axisFormat  %m-%d

    section 阶段一：基础建设
    部署 Harbor              :a1, 2026-07-01, 5d
    Swarm 3 节点集群          :a2, after a1, 5d
    NFS 共享存储              :a3, after a1, 3d
    CI Manager 搭建           :a4, after a2, 5d
    外部 PG + Redis 部署       :a5, after a2, 5d

    section 阶段二：后端适配
    ClusterNode 模型 + API    :b1, after a2, 5d
    SwarmService 适配层       :b2, after b1, 5d
    DockerClient 远程连接      :b3, after b1, 3d
    节点调度器                 :b4, after b2, 3d
    对象存储适配               :b5, after b4, 5d
    Celery Swarm 路由适配      :b6, after b4, 5d

    section 阶段三：CI 流水线
    CI 配置文件                :c1, after a4, 3d
    mTLS 配置 + Build Node     :c2, after a4, 3d
    Trivy + Harbor 集成        :c3, after c1, 3d
    Cosign 签名集成            :c4, after c1, 2d
    镜像 Promote 策略          :c5, after c3, 2d

    section 阶段四：灰度迁移
    并行部署                  :d1, after b6, 3d
    读流量切换                :d2, after d1, 3d
    全量切换                  :d3, after d2, 5d
    旧集群下线                :d4, after d3, 3d
```

**总预计：8–11 周**

---

## 9. 单节点→多节点对比矩阵

| 维度 | 当前单节点 Compose | 多节点 Swarm |
|------|------------------|-------------|
| 部署方式 | `docker compose up -d` | `docker stack deploy` |
| 服务扩展 | `compose scale` (单机) | `docker service scale` (跨节点) |
| 负载均衡 | Nginx 反代 | Traefik + Swarm DNSRR |
| 高可用 | 无（单点） | Manager Raft (3 节点容错 1) + Worker 多副本 |
| 数据持久化 | Docker Volume (本地) | NFS 共享 + 对象存储 |
| 构建方式 | 本地 `docker build` | 分布式 CI Build Node |
| 镜像管理 | 本地 tag | Harbor + Trivy + Cosign |
| docker.sock | 挂载到 backend/celery | 全部移除，使用 Docker API |
| 零停机部署 | 不支持 | rolling update (start-first) |
| 监控 | 无 | Prometheus + Grafana + Loki |
| 日志 | `docker logs` | Fluentd → Loki → Grafana |
| 故障恢复 | 手动 | Swarm 自动 reschedule |
| 安全 | Docker GID 挂载 | mTLS + JWT + 镜像签名 |
| CI | 无 | 完整 GitOps 流水线 |
