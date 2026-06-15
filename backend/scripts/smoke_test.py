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

    clear_approval_failures(1, 1, "127.0.0.1")
    for _ in range(5):
        record_approval_failure(1, 1, "127.0.0.1")
    if not is_approval_allowed(1, 1, "127.0.0.1"):
        ok("approval rate limit after 5 failures (user+run)")
    else:
        fail("approval rate limit", "should block user+run after 5 failures")
    clear_approval_failures(1, 1, "127.0.0.1")

    clear_approval_failures(2, 2, "10.0.0.1")
    for _ in range(5):
        record_approval_failure(2, 2, "10.0.0.1")
    if not is_approval_allowed(2, 99, "10.0.0.1"):
        ok("approval rate limit by IP per run after 5 failures")
    else:
        fail("approval rate limit ip+run", "should block same IP on same run")
    clear_approval_failures(2, 2, "10.0.0.1")

    clear_login_failures("127.0.0.1", "rate_test")
    for _ in range(10):
        record_login_failure("127.0.0.1", "rate_test")
    if not is_login_allowed("127.0.0.1", "rate_test"):
        ok("login rate limit after 10 failures")
    else:
        fail("login rate limit", "should block after 10 failures")
    clear_login_failures("127.0.0.1", "rate_test")

    from app.core.shell_safety import ShellSafetyError, validate_script_context
    from app.services.build_runner_service import render_script

    bad_ctx = {
        "{app_name}": "main;id",
        "{env_name}": "prod",
        "{build_id}": "1",
        "{build_number}": "1",
        "{ref}": "main",
        "{tag}": "main",
        "{branch}": "main",
        "{git_tag}": "",
        "{image_tag}": "main.1",
        "{project_code}": "demo",
        "{workdir}": "/tmp/ws",
        "{repo_url}": "https://github.com/org/repo.git",
        "{publish_target}": "local",
        "{remote_hosts}": "",
        "{build_container_image}": "",
        "{registry_host}": "",
        "{registry_namespace}": "",
        "{registry_url}": "",
        "{registry_username}": "",
    }
    try:
        validate_script_context(bad_ctx)
        fail("script context injection", "should reject shell metachar in app_name")
    except ShellSafetyError:
        ok("script context rejects shell metachar in app_name")

    good_ctx = dict(bad_ctx)
    good_ctx["{app_name}"] = "main_web"
    try:
        rendered = render_script("echo {app_name}", good_ctx)
        if rendered == "echo main_web":
            ok("render_script safe substitution")
        else:
            fail("render_script", repr(rendered))
    except ShellSafetyError as exc:
        fail("render_script good ctx", str(exc))

    from app.services.build_runner_service import _env_for_shell_export, _build_subprocess_env

    leaked = _env_for_shell_export(
        {
            "REGISTRY_HOST": "registry.example.com",
            "REGISTRY_USERNAME": "admin",
            "REGISTRY_PASSWORD": "secret",
            "BUILD_ID": "1",
        }
    )
    if "REGISTRY_PASSWORD" not in leaked and "REGISTRY_USERNAME" not in leaked and leaked.get("REGISTRY_HOST"):
        ok("registry credentials stripped from script env export")
    else:
        fail("registry env strip", repr(leaked))
    sub = _build_subprocess_env({"REGISTRY_PASSWORD": "secret", "BUILD_ID": "2"})
    if "REGISTRY_PASSWORD" not in sub and sub.get("BUILD_ID") == "2":
        ok("registry credentials stripped from subprocess env")
    else:
        fail("subprocess env strip", "REGISTRY_PASSWORD still present")

    from app.core.csrf import WS_CSRF_QUERY, verify_ws_csrf

    class _FakeWs:
        def __init__(self, cookies: dict[str, str], query: dict[str, str]):
            self.cookies = cookies
            self.query_params = query

    token = "test-csrf-token-value"
    if not verify_ws_csrf(_FakeWs({}, {WS_CSRF_QUERY: token})):
        ok("verify_ws_csrf rejects missing cookie")
    else:
        fail("verify_ws_csrf missing cookie", "should be False")

    if not verify_ws_csrf(_FakeWs({"ops_csrf_token": token}, {})):
        ok("verify_ws_csrf rejects missing query")
    else:
        fail("verify_ws_csrf missing query", "should be False")

    if not verify_ws_csrf(_FakeWs({"ops_csrf_token": token}, {WS_CSRF_QUERY: "wrong"})):
        ok("verify_ws_csrf rejects mismatch")
    else:
        fail("verify_ws_csrf mismatch", "should be False")

    if verify_ws_csrf(_FakeWs({"ops_csrf_token": token}, {WS_CSRF_QUERY: token})):
        ok("verify_ws_csrf accepts matching double-submit")
    else:
        fail("verify_ws_csrf match", "should be True")

    from app.middleware.security_headers import CONTENT_SECURITY_POLICY as backend_csp
    import re

    repo_root = Path(__file__).resolve().parents[2]
    frontend_csp_src = (repo_root / "frontend" / "csp.ts").read_text(encoding="utf-8")
    csp_block = frontend_csp_src.split("export const CONTENT_SECURITY_POLICY")[1].split(
        "export const CONTENT_SECURITY_POLICY_DEV"
    )[0]
    frontend_csp = "".join(re.findall(r'"([^"]*)"', csp_block))
    if backend_csp == frontend_csp:
        ok("frontend csp.ts matches backend SecurityHeadersMiddleware")
    else:
        fail("CSP consistency", "frontend/csp.ts != backend CONTENT_SECURITY_POLICY")

    index_html = (repo_root / "frontend" / "index.html").read_text(encoding="utf-8")
    # frame-ancestors is ignored in <meta> per CSP spec, so exclude it from comparison
    meta_csp = backend_csp.replace("frame-ancestors 'none'; ", "")
    if 'http-equiv="Content-Security-Policy"' in index_html and meta_csp in index_html.replace("\n", " "):
        ok("index.html includes Content-Security-Policy meta")
    else:
        fail("index.html CSP meta", "missing or mismatched")

    nginx_conf = (repo_root / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    if f'Content-Security-Policy "{backend_csp}"' in nginx_conf:
        ok("nginx.conf Content-Security-Policy matches backend")
    else:
        fail("nginx CSP", "policy string mismatch")

    from app.services.sftp_service import join_remote_path, normalize_remote_path

    for raw in ("../../etc/passwd", "/../../etc/passwd", "/var/log/../etc/passwd"):
        try:
            normalize_remote_path(raw)
            fail("SFTP path traversal", f"{raw!r} should be rejected")
        except ValueError:
            ok(f"SFTP normalize rejects {raw!r}")
    if normalize_remote_path("/var/log/app") == "/var/log/app":
        ok("SFTP normalize keeps valid path")
    try:
        join_remote_path("/tmp", "..")
        fail("SFTP join_remote_path", "should reject .. name")
    except ValueError:
        ok("SFTP join_remote_path rejects .. segment")

    from app.services.system_settings_service import _resolve_logo_abbr, _sanitize_logo_abbr

    if _sanitize_logo_abbr('"><') == "OP":
        ok("logo abbr rejects SVG injection chars")
    else:
        fail("logo abbr sanitize", "expected OP fallback")
    if _sanitize_logo_abbr('Ab12">') == "AB12":
        ok("logo abbr keeps alphanumeric")
    else:
        fail("logo abbr alphanumeric", _sanitize_logo_abbr('Ab12">'))
    resolved = _resolve_logo_abbr("OpsPlatform", '"><svg/onload=alert(1)>')
    if resolved.isalnum():
        ok("configured logo abbr sanitized in branding API")
    else:
        fail("logo abbr configured", resolved)

    from app.services.branding_url_safety import BrandingUrlError, sanitize_public_logo_url

    for bad in ("javascript:alert(1)", "data:text/html,x", "https://evil.example/logo.png", "//evil.example/x"):
        try:
            sanitize_public_logo_url(bad)
            fail("logo url sanitize", f"{bad!r} should be rejected")
        except BrandingUrlError:
            ok(f"logo url rejects {bad!r}")
    if sanitize_public_logo_url("/api/v1/system/branding/logo") == "/api/v1/system/branding/logo":
        ok("logo url allows branding API path")
    else:
        fail("logo url branding path", "unexpected")

    from app.core.database import SessionLocal
    from app.services.pipeline_build_number import next_build_number

    _sess = SessionLocal()
    try:
        if next_build_number(_sess, 999001) == 1:
            ok("next_build_number starts at 1 for new app_env")
        else:
            fail("next_build_number new env", "expected 1")
    finally:
        _sess.close()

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
