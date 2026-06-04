"""本地冒烟测试：核心 API、CSRF、审批码、Webhook URL 校验。"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

# 使用独立 SQLite，避免污染开发库
_tmp = tempfile.mkdtemp(prefix="ops_smoke_")
_db = Path(_tmp) / "smoke.db"
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_db.as_posix()}")
os.environ.setdefault("APP_ENV", "development")
os.environ.setdefault("PIPELINE_USE_CELERY", "false")

BACKEND_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app.bootstrap import run_bootstrap  # noqa: E402
from app.main import app  # noqa: E402

PASS = 0
FAIL = 0
SKIP = 0


def ok(name: str) -> None:
    global PASS
    PASS += 1
    print(f"  [OK] {name}")


def fail(name: str, detail: str) -> None:
    global FAIL
    FAIL += 1
    print(f"  [FAIL] {name}: {detail}")


def skip(name: str, reason: str) -> None:
    global SKIP
    SKIP += 1
    print(f"  [SKIP] {name}: {reason}")


def main() -> int:
    print("== OpsPlatform smoke test ==")
    print(f"DB: {_db}")

    run_bootstrap()
    client = TestClient(app)

    # --- 公开接口 ---
    r = client.get("/health")
    if r.status_code == 200 and r.json().get("status") == "ok":
        ok("GET /health")
    else:
        fail("GET /health", f"{r.status_code} {r.text[:200]}")

    r = client.get("/api/v1/auth/csrf")
    csrf = r.json().get("csrf_token") if r.status_code == 200 else None
    if r.status_code == 200 and csrf:
        ok("GET /api/v1/auth/csrf")
    else:
        fail("GET /api/v1/auth/csrf", f"{r.status_code} {r.text[:200]}")

    def csrf_headers() -> dict[str, str]:
        token = client.cookies.get("ops_csrf_token") or csrf or ""
        return {"X-CSRF-Token": token} if token else {}

    # CSRF 应拦截无头 POST
    r = client.post("/api/v1/auth/login", json={"username": "x", "password": "y", "auth_type": "local"})
    if r.status_code == 403:
        ok("POST login blocked without CSRF header")
    else:
        fail("CSRF on login", f"expected 403 got {r.status_code}")

    r = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "admin123", "auth_type": "local"},
        headers=csrf_headers(),
    )
    if r.status_code == 200 and client.cookies.get("ops_access_token"):
        ok("POST /auth/login (admin)")
    else:
        fail("POST /auth/login", f"{r.status_code} {r.text[:300]}")
        print("\n无法继续依赖登录的测试。")
        _summary()
        return 1

    auth_h = csrf_headers()

    proj = client.get("/api/v1/projects", headers=auth_h).json()
    pid = proj[0]["id"] if proj else None
    proj_h = {**auth_h, "X-Project-Id": str(pid)} if pid else auth_h

    for path, name, headers in [
        ("/api/v1/auth/me", "GET /auth/me", auth_h),
        ("/api/v1/auth/menus", "GET /auth/menus", auth_h),
        ("/api/v1/projects", "GET /projects", auth_h),
        ("/api/v1/cmdb/credentials", "GET /credentials", proj_h),
        ("/api/v1/registries", "GET /registries", proj_h),
        ("/api/v1/dashboard/stats", "GET /dashboard/stats", auth_h),
        ("/api/v1/system/branding", "GET /system/branding", {}),
        ("/api/v1/rbac/users", "GET /rbac/users", auth_h),
        ("/api/v1/rbac/roles", "GET /rbac/roles", auth_h),
        ("/api/v1/audit/logs", "GET /audit/logs", auth_h),
        ("/api/v1/security/dangerous-rules", "GET /dangerous-rules", auth_h),
        ("/api/v1/cmdb/nodes/tree", "GET /cmdb nodes tree", proj_h),
        ("/api/v1/cmdb/hosts", "GET /cmdb hosts", proj_h),
        ("/api/v1/terminal/hosts", "GET terminal hosts", proj_h),
        ("/api/v1/security/sessions", "GET session recordings", auth_h),
        ("/api/v1/system/settings", "GET system settings", auth_h),
        ("/api/v1/cmdb/asset-grants", "GET asset grants", auth_h),
    ]:
        r = client.get(path, headers=headers)
        if r.status_code == 200:
            ok(name)
        elif not pid and r.status_code == 400:
            skip(name, "no project")
        else:
            fail(name, f"{r.status_code} {r.text[:200]}")

    if pid:
        h = proj_h
        for path, name in [
            (f"/api/v1/projects/{pid}/apps", "GET project apps"),
            (f"/api/v1/projects/{pid}/apps-with-envs", "GET apps-with-envs"),
            ("/api/v1/jobs/templates", "GET job templates"),
            ("/api/v1/jobs/hosts", "GET job hosts"),
            (f"/api/v1/pipeline/runs?project_id={pid}", "GET pipeline runs"),
        ]:
            r = client.get(path, headers=h)
            if r.status_code == 200:
                ok(name)
            else:
                fail(name, f"{r.status_code} {r.text[:200]}")
    else:
        skip("project-scoped APIs", "no projects")

    # CSRF 拦截已登录用户的写操作
    r = client.post("/api/v1/auth/logout")
    if r.status_code == 403:
        ok("POST logout blocked without CSRF when logged in")
    else:
        fail("CSRF logout guard", f"got {r.status_code}")

    # --- 单元：安全模块 ---
    from app.core.url_safety import UnsafeUrlError, assert_safe_webhook_url
    from app.services.pipeline_approval import generate_verification_code

    try:
        assert_safe_webhook_url("https://qyapi.weixin.qq.com/cgi-bin/webhook/send")
        ok("webhook URL allow public HTTPS")
    except UnsafeUrlError as e:
        fail("webhook allow", str(e))

    try:
        assert_safe_webhook_url("https://127.0.0.1/")
        fail("webhook block loopback", "should raise")
    except UnsafeUrlError:
        ok("webhook URL block 127.0.0.1")

    code = generate_verification_code(length=8)
    if len(code) == 8 and code.isalnum():
        ok("approval code format (8 alphanumeric)")
    else:
        fail("approval code", repr(code))

    from app.services.approval_rate_limit import (
        clear_approval_failures,
        is_approval_allowed,
        record_approval_failure,
    )
    from app.services.login_rate_limit import (
        clear_login_failures,
        is_login_allowed,
        record_login_failure,
    )

    clear_approval_failures(1, 1)
    for _ in range(5):
        record_approval_failure(1, 1)
    if not is_approval_allowed(1, 1):
        ok("approval rate limit after 5 failures")
    else:
        fail("approval rate limit", "should block")
    clear_approval_failures(1, 1)

    clear_login_failures("127.0.0.1", "rate_test")
    for _ in range(10):
        record_login_failure("127.0.0.1", "rate_test")
    if not is_login_allowed("127.0.0.1", "rate_test"):
        ok("login rate limit after 10 failures")
    else:
        fail("login rate limit", "should block after 10 failures")
    clear_login_failures("127.0.0.1", "rate_test")

    # logout
    r = client.post("/api/v1/auth/logout", headers=csrf_headers())
    if r.status_code == 200:
        ok("POST /auth/logout")
    else:
        fail("POST /auth/logout", f"{r.status_code}")

    _summary()
    return 0 if FAIL == 0 else 1


def _summary() -> None:
    print()
    print(f"Passed: {PASS}  Failed: {FAIL}  Skipped: {SKIP}")
    if FAIL:
        print("RESULT: FAILED")
    else:
        print("RESULT: PASSED")


if __name__ == "__main__":
    raise SystemExit(main())
