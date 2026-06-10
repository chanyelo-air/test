import os
import tempfile
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.database import SessionLocal, get_db
from app.middleware.permissions import require_permission
from app.models import AuditLog, Host, User
from app.schemas import (
    MessageOut,
    SftpListOut,
    SftpMkdir,
    SftpReadOut,
    SftpRename,
    SftpUploadChunkOut,
    SftpUploadInit,
    SftpUploadInitOut,
    SftpUploadStatusOut,
    SftpWrite,
)
from app.services.auth_engine import auth_engine
from app.services.file_limits_service import sftp_max_upload_bytes, sftp_max_upload_mb
from app.services.sftp_service import join_remote_path, normalize_remote_path, sftp_service
from app.services.sftp_upload_service import (
    SftpUploadError,
    abort_upload,
    complete_upload,
    get_upload_status,
    init_upload,
    save_chunk,
)

router = APIRouter(prefix="/sftp", tags=["SFTP"])


def _audit_sftp(user_id: int, host_id: int, action: str, detail: dict, ip: str | None = None) -> None:
    db = SessionLocal()
    try:
        db.add(
            AuditLog(
                user_id=user_id,
                action=action,
                resource_type="host",
                resource_id=str(host_id),
                host_id=host_id,
                detail=detail,
                ip_address=ip,
            )
        )
        db.commit()
    finally:
        db.close()


def _get_authorized_host(db: Session, user: User, host_id: int) -> Host:
    if not auth_engine.has_func_permission(user, "terminal:connect"):
        raise HTTPException(status_code=403, detail="无 SFTP 功能权限")
    if not auth_engine.can_access_host(db, user, host_id, "ssh_login"):
        raise HTTPException(status_code=403, detail="无权访问该主机 SFTP")
    host = db.query(Host).filter(Host.id == host_id).first()
    if not host:
        raise HTTPException(status_code=404, detail="主机不存在")
    if not host.credential_id:
        raise HTTPException(status_code=400, detail="主机未绑定 SSH 凭证")
    return host


@router.get("/{host_id}/list", response_model=SftpListOut)
def list_directory(
    host_id: int,
    path: str = Query(default="/"),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("terminal:connect")),
):
    host = _get_authorized_host(db, user, host_id)
    try:
        return sftp_service.list_dir(db, host, path)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{host_id}/mkdir", response_model=MessageOut)
def make_directory(
    host_id: int,
    body: SftpMkdir,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("terminal:connect")),
):
    host = _get_authorized_host(db, user, host_id)
    remote_path = join_remote_path(body.path, body.name)
    try:
        sftp_service.mkdir(db, host, remote_path)
        _audit_sftp(user.id, host_id, "sftp:mkdir", {"path": remote_path})
        return MessageOut(message="目录已创建")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/{host_id}/delete", response_model=MessageOut)
def delete_path(
    host_id: int,
    path: str = Query(...),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("terminal:connect")),
):
    _get_authorized_host(db, user, host_id)
    raise HTTPException(status_code=403, detail="SFTP 已禁用删除操作")


@router.post("/{host_id}/rename", response_model=MessageOut)
def rename_path(
    host_id: int,
    body: SftpRename,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("terminal:connect")),
):
    host = _get_authorized_host(db, user, host_id)
    try:
        sftp_service.rename(db, host, body.old_path, body.new_path)
        _audit_sftp(
            user.id,
            host_id,
            "sftp:rename",
            {"old_path": body.old_path, "new_path": body.new_path},
        )
        return MessageOut(message="已重命名")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{host_id}/read", response_model=SftpReadOut)
def read_file(
    host_id: int,
    path: str = Query(...),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("terminal:connect")),
):
    host = _get_authorized_host(db, user, host_id)
    try:
        return sftp_service.read_text(db, host, path)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/{host_id}/write", response_model=MessageOut)
def write_file(
    host_id: int,
    body: SftpWrite,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("terminal:connect")),
):
    host = _get_authorized_host(db, user, host_id)
    try:
        sftp_service.write_text(db, host, body.path, body.content)
        _audit_sftp(user.id, host_id, "sftp:write", {"path": body.path})
        return MessageOut(message="已保存")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{host_id}/download")
def download_file(
    host_id: int,
    path: str = Query(...),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("terminal:connect")),
):
    host = _get_authorized_host(db, user, host_id)
    remote_path = normalize_remote_path(path)
    filename = os.path.basename(remote_path) or "download"
    tmp = tempfile.NamedTemporaryFile(delete=False)
    tmp.close()
    try:
        sftp_service.download(db, host, remote_path, tmp.name)
        _audit_sftp(user.id, host_id, "sftp:download", {"path": remote_path})
        return FileResponse(
            tmp.name,
            filename=filename,
            media_type="application/octet-stream",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
        )
    except Exception as exc:
        if os.path.exists(tmp.name):
            os.unlink(tmp.name)
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{host_id}/upload", response_model=MessageOut)
async def upload_file(
    host_id: int,
    path: str = Query(default="/"),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("terminal:connect")),
):
    host = _get_authorized_host(db, user, host_id)
    remote_dir = normalize_remote_path(path)
    remote_path = join_remote_path(remote_dir, file.filename or "upload.bin")
    tmp_path = None
    try:
        content = await file.read()
        max_bytes = sftp_max_upload_bytes(db)
        if len(content) > max_bytes:
            raise HTTPException(
                status_code=400,
                detail=f"文件超过上限 {sftp_max_upload_mb(db)}MB",
            )
        with tempfile.NamedTemporaryFile(delete=False) as tmp:
            tmp.write(content)
            tmp_path = tmp.name
        sftp_service.upload(db, host, remote_path, tmp_path)
        _audit_sftp(
            user.id,
            host_id,
            "sftp:upload",
            {"path": remote_path, "size": len(content), "filename": file.filename},
        )
        return MessageOut(message="上传成功")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)


@router.post("/{host_id}/upload/init", response_model=SftpUploadInitOut)
def create_upload_session(
    host_id: int,
    body: SftpUploadInit,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("terminal:connect")),
):
    _get_authorized_host(db, user, host_id)
    try:
        return init_upload(
            user.id,
            host_id,
            body.path,
            body.filename,
            body.total_size,
            resume_upload_id=body.upload_id,
            db=db,
        )
    except SftpUploadError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{host_id}/upload/{upload_id}/status", response_model=SftpUploadStatusOut)
def upload_session_status(
    host_id: int,
    upload_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("terminal:connect")),
):
    _get_authorized_host(db, user, host_id)
    try:
        return get_upload_status(user.id, host_id, upload_id)
    except SftpUploadError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{host_id}/upload/{upload_id}/chunk", response_model=SftpUploadChunkOut)
async def upload_session_chunk(
    host_id: int,
    upload_id: str,
    offset: int = Query(..., ge=0),
    chunk: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("terminal:connect")),
):
    _get_authorized_host(db, user, host_id)
    data = await chunk.read()
    try:
        return save_chunk(user.id, host_id, upload_id, offset, data)
    except SftpUploadError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{host_id}/upload/{upload_id}/complete", response_model=MessageOut)
def finish_upload_session(
    host_id: int,
    upload_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("terminal:connect")),
):
    host = _get_authorized_host(db, user, host_id)
    try:
        remote_path, filename, file_size = complete_upload(db, host, user.id, host_id, upload_id)
        _audit_sftp(
            user.id,
            host_id,
            "sftp:upload",
            {
                "path": remote_path,
                "size": file_size,
                "filename": filename,
                "chunked": True,
            },
        )
        return MessageOut(message="上传成功")
    except SftpUploadError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/{host_id}/upload/{upload_id}", response_model=MessageOut)
def cancel_upload_session(
    host_id: int,
    upload_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("terminal:connect")),
):
    _get_authorized_host(db, user, host_id)
    try:
        abort_upload(user.id, host_id, upload_id)
        return MessageOut(message="上传已取消")
    except SftpUploadError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
