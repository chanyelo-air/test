"""平台 Logo 上传与读取。"""

from __future__ import annotations

import mimetypes
from pathlib import Path

from fastapi import HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.models import SystemSetting
from app.services.system_settings_service import BRANDING_LOGO_API_PATH, invalidate_cache
from app.services.file_limits_service import platform_logo_max_bytes, platform_logo_max_mb

ALLOWED_LOGO_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".ico"}

def branding_logo_dir() -> Path:
    path = Path(__file__).resolve().parent.parent.parent / "data" / "uploads" / "branding"
    path.mkdir(parents=True, exist_ok=True)
    return path


def find_branding_logo_file() -> Path | None:
    directory = branding_logo_dir()
    for path in sorted(directory.glob("logo.*")):
        if path.is_file() and path.suffix.lower() in ALLOWED_LOGO_EXTENSIONS:
            return path
    return None


def branding_logo_public_url() -> str | None:
    logo = find_branding_logo_file()
    if not logo:
        return None
    version = int(logo.stat().st_mtime)
    return f"{BRANDING_LOGO_API_PATH}?v={version}"


def _validate_upload(file: UploadFile, content: bytes, db: Session) -> str:
    filename = (file.filename or "").lower()
    ext = Path(filename).suffix
    if ext not in ALLOWED_LOGO_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_LOGO_EXTENSIONS))
        raise HTTPException(status_code=400, detail=f"仅支持 {allowed} 格式")
    max_bytes = platform_logo_max_bytes(db)
    if len(content) > max_bytes:
        raise HTTPException(status_code=400, detail=f"Logo 文件不能超过 {platform_logo_max_mb(db)}MB")
    if ext == ".svg" and b"<script" in content.lower():
        raise HTTPException(status_code=400, detail="SVG 文件不安全")
    return ext


def _set_logo_url(db: Session, url: str | None) -> None:
    row = db.query(SystemSetting).filter(SystemSetting.key == "platform_logo_url").first()
    if url:
        if row:
            row.value = url
            row.is_secret = False
        else:
            db.add(SystemSetting(key="platform_logo_url", value=url, is_secret=False))
    elif row:
        db.delete(row)


def clear_branding_logo_files() -> None:
    directory = branding_logo_dir()
    for path in directory.glob("logo.*"):
        if path.is_file():
            path.unlink(missing_ok=True)


async def save_branding_logo(db: Session, file: UploadFile) -> str:
    content = await file.read()
    ext = _validate_upload(file, content, db)
    clear_branding_logo_files()
    target = branding_logo_dir() / f"logo{ext}"
    target.write_bytes(content)
    url = branding_logo_public_url()
    _set_logo_url(db, url)
    db.commit()
    invalidate_cache()
    return url or BRANDING_LOGO_API_PATH


def delete_branding_logo(db: Session) -> None:
    clear_branding_logo_files()
    _set_logo_url(db, None)
    db.commit()
    invalidate_cache()


def branding_logo_media_type(path: Path) -> str:
    guessed, _ = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream"
