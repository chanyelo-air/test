"""SFTP 大文件分片上传与断点续传（服务端临时落盘后一次性 SFTP 写入）。"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from pathlib import Path

from sqlalchemy.orm import Session

from app.models import Host
from app.services.file_limits_service import sftp_max_upload_bytes, sftp_max_upload_mb
from app.services.sftp_service import join_remote_path, normalize_remote_path, sftp_service

UPLOAD_ROOT = Path(__file__).resolve().parent.parent.parent / "data" / "sftp_uploads"
CHUNK_SIZE = 4 * 1024 * 1024
MIN_CHUNKED_BYTES = 5 * 1024 * 1024
UPLOAD_TTL_SECONDS = 24 * 3600
_lock_guard = threading.Lock()
_upload_locks: dict[str, threading.Lock] = {}


class SftpUploadError(ValueError):
    pass


def _session_dir(upload_id: str) -> Path:
    return UPLOAD_ROOT / upload_id


def _meta_path(upload_id: str) -> Path:
    return _session_dir(upload_id) / "meta.json"


def _data_path(upload_id: str) -> Path:
    return _session_dir(upload_id) / "data.part"


def _lock_for(upload_id: str) -> threading.Lock:
    with _lock_guard:
        if upload_id not in _upload_locks:
            _upload_locks[upload_id] = threading.Lock()
        return _upload_locks[upload_id]


def _load_meta(upload_id: str) -> dict:
    path = _meta_path(upload_id)
    if not path.exists():
        raise SftpUploadError("上传任务不存在或已过期")
    try:
        meta = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise SftpUploadError("上传任务元数据损坏") from exc
    return meta


def _save_meta(upload_id: str, meta: dict) -> None:
    _meta_path(upload_id).write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")


def _verify_owner(meta: dict, user_id: int, host_id: int) -> None:
    if int(meta.get("user_id", -1)) != user_id or int(meta.get("host_id", -1)) != host_id:
        raise SftpUploadError("无权访问该上传任务")


def _sync_received_bytes(upload_id: str, meta: dict) -> int:
    data_path = _data_path(upload_id)
    if not data_path.exists():
        return 0
    actual = os.path.getsize(data_path)
    meta["received_bytes"] = actual
    return actual


def cleanup_expired_uploads() -> int:
    if not UPLOAD_ROOT.exists():
        return 0
    now = time.time()
    removed = 0
    for child in UPLOAD_ROOT.iterdir():
        if not child.is_dir():
            continue
        meta_file = child / "meta.json"
        if not meta_file.exists():
            _remove_session_dir(child.name)
            removed += 1
            continue
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
            updated_at = float(meta.get("updated_at") or meta.get("created_at") or 0)
        except Exception:
            updated_at = 0
        if now - updated_at > UPLOAD_TTL_SECONDS:
            _remove_session_dir(child.name)
            removed += 1
    return removed


def _remove_session_dir(upload_id: str) -> None:
    session_dir = _session_dir(upload_id)
    if session_dir.exists():
        for path in session_dir.iterdir():
            try:
                path.unlink()
            except OSError:
                pass
        try:
            session_dir.rmdir()
        except OSError:
            pass
    with _lock_guard:
        _upload_locks.pop(upload_id, None)


def init_upload(
    user_id: int,
    host_id: int,
    remote_dir: str,
    filename: str,
    total_size: int,
    *,
    resume_upload_id: str | None = None,
    db: Session | None = None,
) -> dict:
    if total_size <= 0:
        raise SftpUploadError("文件大小无效")
    max_bytes = sftp_max_upload_bytes(db)
    if total_size > max_bytes:
        raise SftpUploadError(f"文件超过上限 {sftp_max_upload_mb(db)}MB")

    safe_name = os.path.basename(filename.replace("\\", "/"))
    if not safe_name:
        raise SftpUploadError("文件名无效")
    remote_dir = normalize_remote_path(remote_dir)
    try:
        join_remote_path(remote_dir, safe_name)
    except ValueError as exc:
        raise SftpUploadError(str(exc)) from exc
    UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)
    cleanup_expired_uploads()

    if resume_upload_id:
        try:
            meta = _load_meta(resume_upload_id)
            _verify_owner(meta, user_id, host_id)
            if meta.get("filename") != safe_name or int(meta.get("total_size", 0)) != total_size:
                raise SftpUploadError("续传文件信息不匹配，请重新上传")
            if meta.get("remote_dir") != remote_dir:
                raise SftpUploadError("续传目录不匹配，请重新上传")
            with _lock_for(resume_upload_id):
                received = _sync_received_bytes(resume_upload_id, meta)
                meta["updated_at"] = time.time()
                _save_meta(resume_upload_id, meta)
            return {
                "upload_id": resume_upload_id,
                "chunk_size": CHUNK_SIZE,
                "received_bytes": received,
                "total_size": total_size,
                "resumed": received > 0,
            }
        except SftpUploadError:
            pass

    upload_id = uuid.uuid4().hex
    session_dir = _session_dir(upload_id)
    session_dir.mkdir(parents=True, exist_ok=False)
    _data_path(upload_id).write_bytes(b"")
    now = time.time()
    meta = {
        "upload_id": upload_id,
        "user_id": user_id,
        "host_id": host_id,
        "remote_dir": remote_dir,
        "filename": safe_name,
        "total_size": total_size,
        "received_bytes": 0,
        "created_at": now,
        "updated_at": now,
    }
    _save_meta(upload_id, meta)
    return {
        "upload_id": upload_id,
        "chunk_size": CHUNK_SIZE,
        "received_bytes": 0,
        "total_size": total_size,
        "resumed": False,
    }


def save_chunk(user_id: int, host_id: int, upload_id: str, offset: int, data: bytes) -> dict:
    if not data:
        raise SftpUploadError("空分片")
    if offset < 0:
        raise SftpUploadError("分片偏移无效")

    with _lock_for(upload_id):
        meta = _load_meta(upload_id)
        _verify_owner(meta, user_id, host_id)
        expected = int(meta.get("received_bytes", 0))
        total_size = int(meta["total_size"])
        if offset != expected:
            actual = _sync_received_bytes(upload_id, meta)
            _save_meta(upload_id, meta)
            raise SftpUploadError(f"分片偏移不匹配，期望 {actual}，收到 {offset}")
        if offset + len(data) > total_size:
            raise SftpUploadError("分片超出文件总大小")

        data_path = _data_path(upload_id)
        with open(data_path, "r+b") as handle:
            handle.seek(offset)
            handle.write(data)

        received = offset + len(data)
        meta["received_bytes"] = received
        meta["updated_at"] = time.time()
        _save_meta(upload_id, meta)
        return {
            "upload_id": upload_id,
            "received_bytes": received,
            "total_size": total_size,
        }


def get_upload_status(user_id: int, host_id: int, upload_id: str) -> dict:
    meta = _load_meta(upload_id)
    _verify_owner(meta, user_id, host_id)
    with _lock_for(upload_id):
        received = _sync_received_bytes(upload_id, meta)
        meta["updated_at"] = time.time()
        _save_meta(upload_id, meta)
    total_size = int(meta["total_size"])
    return {
        "upload_id": upload_id,
        "filename": meta["filename"],
        "received_bytes": received,
        "total_size": total_size,
        "complete": received >= total_size,
    }


def complete_upload(db: Session, host: Host, user_id: int, host_id: int, upload_id: str) -> tuple[str, str, int]:
    with _lock_for(upload_id):
        meta = _load_meta(upload_id)
        _verify_owner(meta, user_id, host_id)
        received = _sync_received_bytes(upload_id, meta)
        total_size = int(meta["total_size"])
        if received != total_size:
            raise SftpUploadError(f"文件未传完（{received}/{total_size}）")
        data_path = _data_path(upload_id)
        if not data_path.exists() or os.path.getsize(data_path) != total_size:
            raise SftpUploadError("临时文件大小校验失败")

        remote_path = join_remote_path(meta["remote_dir"], meta["filename"])
        filename = meta["filename"]
        sftp_service.upload(db, host, remote_path, str(data_path))
        _remove_session_dir(upload_id)
        return remote_path, filename, total_size


def abort_upload(user_id: int, host_id: int, upload_id: str) -> None:
    meta = _load_meta(upload_id)
    _verify_owner(meta, user_id, host_id)
    with _lock_for(upload_id):
        _remove_session_dir(upload_id)
