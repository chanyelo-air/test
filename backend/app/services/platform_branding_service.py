"""平台 Logo 读取（上传/删除由商业包 opsplatform-commercial 提供）。"""

from __future__ import annotations

import mimetypes
from pathlib import Path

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
    from app.services.system_settings_service import BRANDING_LOGO_API_PATH

    logo = find_branding_logo_file()
    if not logo:
        return None
    version = int(logo.stat().st_mtime)
    return f"{BRANDING_LOGO_API_PATH}?v={version}"


def branding_logo_media_type(path: Path) -> str:
    guessed, _ = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream"
