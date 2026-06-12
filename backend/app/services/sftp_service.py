import posixpath
import stat
from datetime import datetime, timezone

import paramiko
from sqlalchemy.orm import Session

from app.models import Host
from app.services.file_limits_service import sftp_max_read_bytes, sftp_max_read_kb
from app.services.ssh_tunnel import close_ssh_client, open_ssh_client


def _safe_remote_name(name: str) -> str:
    base = posixpath.basename((name or "").replace("\\", "/"))
    if not base or base in (".", ".."):
        raise ValueError("非法文件名")
    return base


def normalize_remote_path(path: str) -> str:
    """规范化远程 Linux 路径（SFTP/SSH 始终为 POSIX，勿用 os.path）。"""
    raw = (path or "/").replace("\\", "/").strip()
    if not raw or raw == ".":
        return "/"
    if not raw.startswith("/"):
        raw = f"/{raw}"
    for segment in raw.split("/"):
        if segment == "..":
            raise ValueError("非法路径")
    normalized = posixpath.normpath(raw)
    if normalized in ("", "."):
        return "/"
    if not normalized.startswith("/"):
        normalized = f"/{normalized}"
    if normalized == "/.." or "/../" in normalized or normalized.endswith("/.."):
        raise ValueError("非法路径")
    return normalized


def join_remote_path(base: str, name: str) -> str:
    safe_name = _safe_remote_name(name)
    base = normalize_remote_path(base)
    if base == "/":
        return normalize_remote_path(f"/{safe_name}")
    return normalize_remote_path(f"{base}/{safe_name}")


def parent_remote_path(path: str) -> str | None:
    normalized = normalize_remote_path(path)
    if normalized == "/":
        return None
    parent = posixpath.dirname(normalized)
    return normalize_remote_path(parent)


class SftpService:
    def _open(self, db: Session, host: Host):
        client, jump = open_ssh_client(db, host)
        sftp = client.open_sftp()
        return client, jump, sftp

    def _close(self, client, jump, sftp) -> None:
        try:
            if sftp:
                sftp.close()
        except Exception:
            pass
        close_ssh_client(client, jump)

    def list_dir(self, db: Session, host: Host, path: str) -> dict:
        remote_path = normalize_remote_path(path)
        client, jump, sftp = self._open(db, host)
        try:
            entries = []
            for attr in sftp.listdir_attr(remote_path):
                name = attr.filename
                if name in (".", ".."):
                    continue
                entries.append(
                    {
                        "name": name,
                        "path": join_remote_path(remote_path, name),
                        "size": int(attr.st_size or 0),
                        "is_dir": stat.S_ISDIR(attr.st_mode),
                        "mtime": datetime.fromtimestamp(attr.st_mtime, tz=timezone.utc).isoformat()
                        if attr.st_mtime
                        else None,
                    }
                )
            entries.sort(key=lambda item: (not item["is_dir"], item["name"].lower()))
            return {
                "path": remote_path,
                "parent": parent_remote_path(remote_path),
                "entries": entries,
            }
        finally:
            self._close(client, jump, sftp)

    def mkdir(self, db: Session, host: Host, path: str) -> None:
        remote_path = normalize_remote_path(path)
        client, jump, sftp = self._open(db, host)
        try:
            sftp.mkdir(remote_path)
        finally:
            self._close(client, jump, sftp)

    def remove(self, db: Session, host: Host, path: str) -> None:
        remote_path = normalize_remote_path(path)
        client, jump, sftp = self._open(db, host)
        try:
            try:
                sftp.remove(remote_path)
            except OSError:
                self._rmtree(sftp, remote_path)
        finally:
            self._close(client, jump, sftp)

    def _rmtree(self, sftp: paramiko.SFTPClient, path: str) -> None:
        for entry in sftp.listdir_attr(path):
            child = join_remote_path(path, entry.filename)
            if stat.S_ISDIR(entry.st_mode):
                self._rmtree(sftp, child)
            else:
                sftp.remove(child)
        sftp.rmdir(path)

    def rename(self, db: Session, host: Host, old_path: str, new_path: str) -> None:
        client, jump, sftp = self._open(db, host)
        try:
            sftp.rename(normalize_remote_path(old_path), normalize_remote_path(new_path))
        finally:
            self._close(client, jump, sftp)

    def read_text(self, db: Session, host: Host, path: str) -> dict:
        remote_path = normalize_remote_path(path)
        client, jump, sftp = self._open(db, host)
        try:
            attr = sftp.stat(remote_path)
            if stat.S_ISDIR(attr.st_mode):
                raise ValueError("不能读取目录")
            if attr.st_size and attr.st_size > sftp_max_read_bytes(db):
                limit_kb = sftp_max_read_kb(db)
                raise ValueError(f"文件超过 {limit_kb}KB，请下载查看")
            with sftp.open(remote_path, "r") as remote_file:
                data = remote_file.read()
            if isinstance(data, bytes):
                content = data.decode("utf-8", errors="replace")
            else:
                content = str(data)
            return {"path": remote_path, "content": content, "size": int(attr.st_size or 0)}
        finally:
            self._close(client, jump, sftp)

    def write_text(self, db: Session, host: Host, path: str, content: str) -> None:
        remote_path = normalize_remote_path(path)
        client, jump, sftp = self._open(db, host)
        try:
            with sftp.open(remote_path, "w") as remote_file:
                remote_file.write(content.encode("utf-8"))
        finally:
            self._close(client, jump, sftp)

    def download(self, db: Session, host: Host, path: str, local_path: str) -> None:
        remote_path = normalize_remote_path(path)
        client, jump, sftp = self._open(db, host)
        try:
            sftp.get(remote_path, local_path)
        finally:
            self._close(client, jump, sftp)

    def upload(self, db: Session, host: Host, path: str, local_path: str) -> None:
        remote_path = normalize_remote_path(path)
        client, jump, sftp = self._open(db, host)
        try:
            sftp.put(local_path, remote_path)
        finally:
            self._close(client, jump, sftp)


sftp_service = SftpService()
