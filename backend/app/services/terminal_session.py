import asyncio
import json
import logging
import time
from threading import Thread

from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.models import Host
from app.services.auth_engine import auth_engine
from app.services.security import security_service
from app.services.session_cast_recorder import SessionCastRecorder
from app.services.ssh_host_keys import (
    log_ssh_connect_error,
    user_safe_ssh_connect_error,
    user_safe_terminal_read_error,
)
from app.services.ssh_tunnel import close_ssh_client, open_ssh_client
from app.services.terminal_guard import check_dangerous_command
from app.services.terminal_session_registry import touch as touch_session_registry

logger = logging.getLogger(__name__)


class SpugSSHSession:
    """对齐 Spug SSHConsumer 的 WebSSH 实现。"""

    def __init__(
        self,
        websocket,
        db: Session,
        host: Host,
        user_id: int,
        ip_address: str | None,
        *,
        username: str | None = None,
        session_token: str | None = None,
        idle_seconds: int = 0,
    ) -> None:
        self.websocket = websocket
        self.db = db
        self.host = host
        self.user_id = user_id
        self.username = username
        self.ip_address = ip_address
        self.session_token = session_token
        self.idle_seconds = max(0, int(idle_seconds or 0))
        self.loop = asyncio.get_running_loop()
        self.ssh = None
        self.jump_client = None
        self.chan = None
        self.line_buffer = ""
        self.closed = False
        self.session_record_id: int | None = None
        self.cast_recorder = None
        self.term_cols = 120
        self.term_rows = 40

    def _send_text(self, text: str) -> None:
        asyncio.run_coroutine_threadsafe(self.websocket.send_text(text), self.loop)

    async def close_with_message(self, content: str) -> None:
        await self.websocket.send_text(f"\r\n\x1b[31m{content}\x1b[0m\r\n")
        self._record_output(f"\r\n[system] {content}\r\n")
        await self.websocket.close()

    def _audit(self, action: str, detail: dict) -> None:
        from app.services.audit_service import record_audit_standalone

        record_audit_standalone(
            user_id=self.user_id,
            action=action,
            resource_type="host",
            resource_id=str(self.host.id),
            host_id=self.host.id,
            detail=detail,
            ip_address=self.ip_address,
            actor_username=self.username,
        )

    def _record_output(self, text: str) -> None:
        if self.cast_recorder:
            self.cast_recorder.record_output(text)

    def _record_input(self, text: str) -> None:
        if self.cast_recorder:
            self.cast_recorder.record_input(text)

    def _flush_recording(self) -> None:
        if self.cast_recorder:
            self.cast_recorder.flush(sync=True)

    def _start_session_record(self) -> None:
        db = SessionLocal()
        try:
            record = security_service.start_session_record(
                db, self.user_id, self.host.id, self.ip_address
            )
            self.session_record_id = record.id
            self.cast_recorder = SessionCastRecorder(
                    record.id,
                    width=self.term_cols,
                    height=self.term_rows,
                    title=f"{self.host.name} ({self.host.hostname})",
                )
        finally:
            db.close()

    def _end_session_record(self, status: str = "closed") -> None:
        if self.cast_recorder:
            self.cast_recorder.flush(sync=True)
            self.cast_recorder = None
        if not self.session_record_id:
            return
        db = SessionLocal()
        try:
            security_service.end_session_record(db, self.session_record_id, status=status)
        finally:
            db.close()
        self.session_record_id = None

    def loop_read(self) -> None:
        is_ready = False
        pending = b""
        while not self.closed and self.chan:
            try:
                if self.chan.recv_ready():
                    out = self.chan.recv(32 * 1024)
                    if not out:
                        self._send_text("\r\n\r\n\x1b[31mConnection is closed.\x1b[0m\r\n")
                        break
                    pending += out
                    try:
                        text = pending.decode()
                    except UnicodeDecodeError:
                        try:
                            text = pending.decode(encoding="GBK")
                        except UnicodeDecodeError:
                            time.sleep(0.01)
                            if self.chan.recv_ready():
                                continue
                            text = pending.decode(errors="ignore")
                    if not is_ready:
                        self._send_text("\033[2J\033[3J\033[1;1H")
                        is_ready = True
                    self._send_text(text)
                    self._record_output(text)
                    pending = b""
                else:
                    if self.chan.exit_status_ready():
                        self._send_text("\r\n\r\n\x1b[31mConnection is closed.\x1b[0m\r\n")
                        break
                    time.sleep(0.01)
            except Exception as exc:
                logger.exception("WebTerminal read error host_id=%s user_id=%s", self.host.id, self.user_id)
                self._send_text(f"\r\n\x1b[31m{user_safe_terminal_read_error()}\x1b[0m\r\n")
                break
        self.close()

    def handle_client_data(self, data: str) -> bool:
        if not self.chan:
            return False

        blocked = False
        blocked_rule: str | None = None

        for char in data:
            if char in ("\r", "\n"):
                cmd = self.line_buffer.strip()
                self.line_buffer = ""
                if cmd:
                    dangerous, rule = check_dangerous_command(cmd, scope="webssh")
                    self._audit(
                        "terminal:command",
                        {"host": self.host.name, "command": cmd, "blocked": dangerous, "rule": rule},
                    )
                    if dangerous:
                        blocked = True
                        blocked_rule = rule
                        self._audit(
                            "terminal:blocked",
                            {"host": self.host.name, "command": cmd, "rule": rule},
                        )
                        break
            elif char in ("\x7f", "\b"):
                if self.line_buffer:
                    self.line_buffer = self.line_buffer[:-1]
            elif char == "\x03":
                self.line_buffer = ""
            elif char.isprintable() or char == "\t":
                self.line_buffer += char

        if blocked:
            try:
                self.chan.send("\x03")
            except Exception:
                pass
            self._send_text(f"\r\n\x1b[41m\x1b[37m 高危指令已阻断: {blocked_rule} \x1b[0m\r\n")
            self._record_output(f"\r\n[blocked] {blocked_rule}\r\n")
            return True

        self.chan.send(data)
        self._record_input(data)
        return True

    def resize(self, cols: int, rows: int) -> None:
        self.term_cols = cols
        self.term_rows = rows
        if self.cast_recorder:
            self.cast_recorder.record_resize(cols, rows)
        if self.chan:
            self.chan.resize_pty(cols, rows)

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        try:
            if self.chan:
                self.chan.close()
        except Exception:
            pass
        close_ssh_client(self.ssh, self.jump_client)
        self.ssh = None
        self.jump_client = None
        self.chan = None
        if self.session_record_id:
            self._end_session_record(status="closed")
        self._audit("terminal:disconnect", {"host": self.host.name})

    async def run(self) -> None:
        await self.websocket.send_text("\r\n正在连接至主机 ...")
        try:
            self.ssh, self.jump_client = open_ssh_client(self.db, self.host)
            self.chan = self.ssh.invoke_shell(term="xterm")
            transport = self.chan.transport
            if transport:
                transport.set_keepalive(30)
            self._start_session_record()
            self._audit("terminal:connect", {"host": self.host.name, "session_id": self.session_record_id})
        except Exception as exc:
            log_ssh_connect_error(exc, host_id=self.host.id, user_id=self.user_id)
            await self.close_with_message(user_safe_ssh_connect_error(exc))
            return

        Thread(target=self.loop_read, daemon=True).start()

        last_activity = time.monotonic()
        try:
            while not self.closed:
                if self.idle_seconds > 0:
                    elapsed = time.monotonic() - last_activity
                    remaining = self.idle_seconds - elapsed
                    if remaining <= 0:
                        mins = max(1, self.idle_seconds // 60)
                        await self.close_with_message(f"会话因 {mins} 分钟无操作已自动断开")
                        self._audit(
                            "terminal:idle_timeout",
                            {"host": self.host.name, "idle_seconds": self.idle_seconds},
                        )
                        break
                    try:
                        msg = await asyncio.wait_for(self.websocket.receive(), timeout=remaining)
                    except asyncio.TimeoutError:
                        mins = max(1, self.idle_seconds // 60)
                        await self.close_with_message(f"会话因 {mins} 分钟无操作已自动断开")
                        self._audit(
                            "terminal:idle_timeout",
                            {"host": self.host.name, "idle_seconds": self.idle_seconds},
                        )
                        break
                else:
                    msg = await self.websocket.receive()
                if msg["type"] == "websocket.disconnect":
                    break
                text = msg.get("text")
                if not text:
                    continue
                payload = json.loads(text)
                resize = payload.get("resize")
                if resize and len(resize) == 2:
                    self.resize(int(resize[0]), int(resize[1]))
                    continue
                data = payload.get("data")
                if data is not None:
                    last_activity = time.monotonic()
                    touch_session_registry(self.user_id, self.session_token, self.idle_seconds)
                    if not self.handle_client_data(data):
                        await self.close_with_message("会话已因高危指令被强制断开")
                        break
        finally:
            self.close()


def get_connectable_hosts(db: Session, user) -> list[Host]:
    if user.is_superuser:
        return db.query(Host).order_by(Host.id.desc()).all()
    hosts = db.query(Host).all()
    return [h for h in hosts if auth_engine.can_access_host(db, user, h.id, "ssh_login")]
