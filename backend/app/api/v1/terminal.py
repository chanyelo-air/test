import logging

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from sqlalchemy.orm import Session, joinedload

from app.core.auth_cookies import read_ws_access_token
from app.core.csrf import verify_ws_csrf
from app.core.database import SessionLocal, get_db
from app.core.security import decode_access_token
from app.middleware.permissions import require_permission
from app.models import Host, Role, User
from app.schemas import HostOut
from app.services.auth_engine import auth_engine
from app.services.system_settings_service import get_cached
from app.services.terminal_guard import list_dangerous_patterns
from app.services.terminal_session import SpugSSHSession, get_connectable_hosts
from app.services.terminal_session_registry import release as release_terminal_session
from app.services.terminal_session_registry import try_acquire as acquire_terminal_session
from app.services.terminal_connect_rate_limit import (
    is_terminal_connect_allowed,
    record_terminal_connect,
)
from app.services.token_version_service import verify_token_payload_for_user
from app.services.ssh_host_keys import user_safe_terminal_session_error

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/terminal", tags=["WebTerminal"])
# Spug 兼容路由: /api/v1/ws/ssh/{id}/
ws_router = APIRouter(tags=["WebTerminal"])


class TerminalHostOut(HostOut):
    jump_host_name: str | None = None
    has_credential: bool = False


async def _handle_ssh_websocket(websocket: WebSocket, host_id: int):
    # Spug 模式：先 accept，再鉴权并推送可读错误
    await websocket.accept()

    if not verify_ws_csrf(websocket):
        await websocket.send_text(
            "\r\n\x1b[31mCSRF 校验失败，请刷新页面后重试。\x1b[0m\r\n"
        )
        await websocket.close(code=4403)
        return

    client_host = websocket.client.host if websocket.client else None
    client_ip = client_host or "unknown"
    if not is_terminal_connect_allowed(client_ip):
        await websocket.send_text("\r\n\x1b[31m终端连接过于频繁，请稍后再试。\x1b[0m\r\n")
        await websocket.close()
        return

    access_token = read_ws_access_token(websocket)
    if not access_token:
        await websocket.send_text("\r\n\x1b[31m用户身份验证失败，请重新登录。\x1b[0m\r\n")
        await websocket.close()
        return

    payload = decode_access_token(access_token)
    if not payload or "sub" not in payload:
        await websocket.send_text("\r\n\x1b[31m令牌无效或已过期，请重新登录。\x1b[0m\r\n")
        await websocket.close()
        return

    db = SessionLocal()
    user = None
    host = None
    try:
        user = (
            db.query(User)
            .options(joinedload(User.roles).joinedload(Role.permissions))
            .filter(User.id == int(payload["sub"]), User.is_active.is_(True))
            .first()
        )
        if not user:
            await websocket.send_text("\r\n\x1b[31m用户不存在或已禁用。\x1b[0m\r\n")
            await websocket.close()
            return
        if not verify_token_payload_for_user(payload, user):
            await websocket.send_text("\r\n\x1b[31m登录状态已失效，请重新登录。\x1b[0m\r\n")
            await websocket.close()
            return
        if not auth_engine.has_func_permission(user, "terminal:connect"):
            await websocket.send_text("\r\n\x1b[31m你当前无 WebTerminal 功能权限。\x1b[0m\r\n")
            await websocket.close()
            return
        if not auth_engine.can_access_host(db, user, host_id, "ssh_login"):
            await websocket.send_text("\r\n\x1b[31m你无权登录该主机，请联系管理员授予 ssh_login 资产权限。\x1b[0m\r\n")
            await websocket.close()
            return

        if not is_terminal_connect_allowed(client_ip, user.id):
            await websocket.send_text("\r\n\x1b[31m终端连接过于频繁，请稍后再试。\x1b[0m\r\n")
            await websocket.close()
            return

        host = db.query(Host).filter(Host.id == host_id).first()
        if not host:
            await websocket.send_text("\r\n\x1b[31m未找到指定主机，请刷新页面重试。\x1b[0m\r\n")
            await websocket.close()
            return
        if not host.credential_id:
            await websocket.send_text(
                "\r\n\x1b[31m主机未绑定 SSH 凭证，请先在密钥中心 → 凭证管理添加密钥，并在主机上绑定。\x1b[0m\r\n"
            )
            await websocket.close()
            return

        record_terminal_connect(client_ip, user.id)
        idle_minutes = int(get_cached("terminal_idle_timeout_minutes", db) or 0)
        idle_seconds = idle_minutes * 60 if idle_minutes > 0 else 0
        max_sessions = int(get_cached("terminal_max_sessions_per_user", db) or 0)
        session_token = acquire_terminal_session(
            user.id,
            max_sessions,
            idle_seconds=idle_seconds,
        )
        if session_token is None:
            await websocket.send_text(
                f"\r\n\x1b[31m已达单用户并发会话上限（{max_sessions}），请先关闭其他终端窗口。\x1b[0m\r\n"
            )
            await websocket.close()
            return
        try:
            session = SpugSSHSession(
                websocket,
                db,
                host,
                user.id,
                client_host,
                username=user.username,
                session_token=session_token,
                idle_seconds=idle_seconds,
            )
            await session.run()
        finally:
            release_terminal_session(user.id, session_token)
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.exception(
            "WebTerminal session error host_id=%s user_id=%s",
            host_id,
            user.id if user else None,
        )
        try:
            await websocket.send_text(f"\r\n\x1b[31m{user_safe_terminal_session_error()}\x1b[0m\r\n")
        except Exception:
            pass
    finally:
        db.close()


@router.get("/hosts", response_model=list[TerminalHostOut])
def list_terminal_hosts(
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("terminal:connect")),
):
    hosts = get_connectable_hosts(db, user)
    result = []
    for h in hosts:
        jump_name = None
        if h.jump_host_id:
            jump = db.query(Host).filter(Host.id == h.jump_host_id).first()
            jump_name = jump.name if jump else None
        item = TerminalHostOut.model_validate(h)
        result.append(
            item.model_copy(update={"jump_host_name": jump_name, "has_credential": bool(h.credential_id)})
        )
    return result


@router.get("/dangerous-patterns")
def get_dangerous_patterns(_: User = Depends(require_permission("terminal:connect"))):
    return list_dangerous_patterns()


@router.websocket("/ws/{host_id}")
async def terminal_websocket_legacy(websocket: WebSocket, host_id: int):
    await _handle_ssh_websocket(websocket, host_id)


@router.websocket("/ws/{host_id}/")
async def terminal_websocket_legacy_slash(websocket: WebSocket, host_id: int):
    await _handle_ssh_websocket(websocket, host_id)


@ws_router.websocket("/ws/ssh/{host_id}")
async def terminal_websocket_spug(websocket: WebSocket, host_id: int):
    """Web 终端：仅 Cookie 鉴权（/api/v1/ws/ssh/{host_id}）。"""
    await _handle_ssh_websocket(websocket, host_id)


@ws_router.websocket("/ws/ssh/{host_id}/")
async def terminal_websocket_spug_slash(websocket: WebSocket, host_id: int):
    await _handle_ssh_websocket(websocket, host_id)
