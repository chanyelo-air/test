"""平台 Logo URL 白名单：禁止任意外链。"""

from __future__ import annotations

BRANDING_LOGO_API_PATH = "/api/v1/system/branding/logo"


class BrandingUrlError(ValueError):
    pass


def sanitize_public_logo_url(url: str | None) -> str | None:
    text = (url or "").strip()
    if not text:
        return None
    if text.startswith(BRANDING_LOGO_API_PATH):
        return text
    if text.startswith("/") and not text.startswith("//"):
        if ".." in text.split("/"):
            raise BrandingUrlError("Logo 路径非法")
        return text
    raise BrandingUrlError("Logo 仅允许本平台上传统径或站内相对路径，禁止外部 URL")
