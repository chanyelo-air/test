# AGENTS.md — OpsPlatform

Compact reference for OpenCode sessions. Every line answers "would an agent likely miss this without help?"

## Architecture

```
frontend/          → Vue 3 SPA (Vite 6 + Element Plus + Pinia + vue-router)
backend/app/       → FastAPI + SQLAlchemy 2.0 + Pydantic v2 + Celery
├── api/v1/        → Route modules (one file per domain)
├── services/      → 62 module-level service files, no classes
├── models/__init__.py  → ALL SQLAlchemy models in ONE ~700-line file
├── schemas/__init__.py → Pydantic v2 schemas (barely used — most live in api/ modules)
├── core/          → config, database, security, crypto, csrf
├── middleware/     → CSRF, security headers, RBAC
└── tasks/         → Celery async tasks
```

Entrypoints: `backend/app/main.py` (FastAPI lifespan), `frontend/src/main.ts` (Vue app).

## Commands

| Action | Command |
|--------|---------|
| Dev backend | `cd backend && pip install -r requirements.txt && uvicorn app.main:app --reload --port 8000` |
| Dev frontend | `cd frontend && npm install && npm run dev` |
| Build Docker (CN) | `powershell -File scripts/docker-build.ps1` or `bash scripts/docker-build.sh` |
| Start compose | `docker compose up -d` (dev) / `docker compose -f docker-compose.prod.yml up -d` (prod) |
| Prod secrets | `scripts/generate_prod_secrets.sh` / `.ps1` |
| Smoke test | `cd backend && python scripts/smoke_test.py` |

**No test runner, no linter, no typecheck, no CI** — there are zero test files, no pytest config, no `.github/` dir. Everything is manual QA.

### Frontend dev proxy

Vite dev server (`npm run dev`) proxies `/api` → `http://127.0.0.1:8000` and `/health`, with WebSocket upgrade enabled for pipeline logs. Vite dev HMR requires the dev CSP (`'unsafe-inline' 'unsafe-eval'`) — see `csp.ts`.

## Important gotchas

### DB bootstrap

The entrypoint (`docker-entrypoint.sh`) runs `python -m app.bootstrap` before uvicorn starts. Bootstrap creates tables + seeds + runs light migrations. With `--reload` on SQLite, code reloads don't re-run bootstrap — you may need to restart the process after model changes.

### No Alembic

Despite `alembic` in requirements.txt, all schema changes go through inline `run_light_migrations()` in `app/scripts/migrate.py`. This file is ~615 lines of imperative `ALTER TABLE` SQL for both SQLite and PostgreSQL. When adding columns, add both the model field AND a migration clause.

### Settings priority

1. `data/system_config.json` (encrypted, set via UI) — highest priority for infra URLs
2. `.env` file (project root, NOT `backend/.env`)
3. Hard-coded defaults in `app/core/config.py`

The bootstrap file can encrypt `database_url`, `redis_url`, `celery_broker_url`, etc. via `try_decrypt_secret()`.

### Production security gates

`validate_production_secrets()` in `app/core/security_checks.py` rejects weak default keys when `APP_ENV=production`. It also requires `COOKIE_SECURE=true`. Startup will fail with a clear error message.

## Frontend conventions

- `<script setup lang="ts">`, no `export default`. `defineProps<T>()` / `defineEmits<T>()` with generics.
- API objects in `frontend/src/api/index.ts`: `export const pipelineApi = { ... }` using `api.get<T>()` / `api.post<T>()`.
  Axios instance (`http.ts`) auto-attaches `X-Project-Id` header from localStorage + CSRF token from cookie.
- Router: `useRouter()` + `router.push()`, permission guard via `useAuthStore().allowedMenuPaths`.
- Element Plus icons registered globally in `main.ts` via `app.component(key, component)`.
- TS strict mode, no `any`. `build.target: es2021`, `minifyIdentifiers: false` (fixes xterm.js `||=` issue).
- Web terminal opens in a **separate browser window** via `openTerminalWindow()` → `/terminal` standalone route.
- Chunk load errors auto-recover by reloading the app (`router.onError` + `sessionStorage` guard).

## Backend conventions

- SQLAlchemy 2.0 `Mapped[]` + `mapped_column()`, Pydantic v2 `BaseModel` + `ConfigDict(from_attributes=True)`.
- All models in `app.models` → single re-export `__init__.py`. Import from `app.models` directly.
- All services in `app.services` as module-level functions, never classes.
- `APIRouter(prefix="/...")` + dependencies from `app.api.deps`.
- Mutations require CSRF (`X-CSRF-Token` header + `ops_csrf_token` cookie). Bearer-only API calls (no cookie) are exempt.
- AES-256-GCM encryption via `app.core.crypto.encrypt_secret` / `decrypt_secret`.
- Webhook URLs validated via `app.core.url_safety` (HTTPS + SSRF guard).
- Permissions defined in `app/config/permission_catalog.py`; enforced with `Depends(require_permission("..."))`.
- All business data isolated by `project_id`; frontend sends `X-Project-Id` header; backend resolves via `get_current_project_id`.
- Dev uses SQLite (WAL mode), prod uses PostgreSQL 16. `UVICORN_WORKERS` must be 1 for SQLite (thread safety).
- Celery config lives in `app/tasks/celery_app.py` with auto-apply on startup.

## CSP — keep 3 files in sync

Changes to Content-Security-Policy must touch **all 3**:
1. `frontend/csp.ts` — source of truth for both dev and prod headers
2. `frontend/nginx.conf` — production nginx `add_header`
3. `backend/app/middleware/security_headers.py` — FastAPI middleware (API-only responses)

`frame-ancestors` must be HTTP header only (nginx/backend), never `<meta>` tag.

## Docker specifics

- Backend image includes docker CLI + compose plugin (`docker:27.5.1`, `compose:2.24.5`) in a multi-stage build.
- Frontend: `node:20-alpine` build stage → `nginx:1.27-alpine` runtime.
- Both backend and celery containers mount `/var/run/docker.sock` for Docker Compose operations.
- `docker-entrypoint.sh` fixes socket permissions via `gosu` + dynamic group membership.
- CN mirror builds: `--build-arg USE_CN_MIRROR=1` + `PIP_INDEX` / `NPM_REGISTRY`. See `scripts/docker-build.ps1` / `.sh`.
- `.env` lives at **project root**, NOT `backend/.env`. The backend reads `DATABASE_URL`, `REDIS_URL`, etc. from there.
- LDAP test environment: `docker compose -f docker-compose.ldap.yml up -d` (separate compose file).

## Repository quirks

- `.opencode/` directory does not exist. The `opencode.json` config file is also absent.
- `docs/` has comprehensive Chinese documentation: system architecture, deployment, security, and a pipeline parameter reference.
- `docs/adr/ADR-008-roboto-csp-font-fix.md` — one ADR about Roboto font + CSP.
- The only schemas file is `backend/app/schemas/cluster.py` — most endpoint schemas are defined inline in API modules.
