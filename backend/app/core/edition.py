"""版本与功能开关（Open Core：商业能力由 opsplatform-commercial 闭源包提供）。"""

from __future__ import annotations

from app.core.config import settings
from app.core.plugins import commercial_feature_enabled, get_commercial_plugin

# 菜单路径 → 商业功能 ID（名称仅用于菜单过滤）
MENU_FEATURE_MAP: dict[str, str] = {
    "/system/asset-grants": "asset_grants",
    "/security/sessions": "session_recordings",
    "/security/dangerous-rules": "dangerous_rules",
}


def _is_opensource_edition_flag() -> bool:
    return settings.app_edition.lower() in ("opensource", "oss", "community")


def is_commercial_edition() -> bool:
    if _is_opensource_edition_flag():
        return False
    plugin = get_commercial_plugin()
    if plugin and plugin.is_active():
        return True
    return False


def is_feature_enabled(feature: str) -> bool:
    if _is_opensource_edition_flag():
        return False
    return commercial_feature_enabled(feature)


def enabled_features() -> dict[str, bool]:
    plugin = get_commercial_plugin()
    if plugin:
        return plugin.enabled_features()
    names = (
        "asset_grants",
        "ldap",
        "session_recordings",
        "dangerous_rules",
        "pipeline_approval",
        "cloud_sync",
        "retention",
        "branding",
    )
    return {name: False for name in names}


def edition_info() -> dict:
    plugin = get_commercial_plugin()
    edition = settings.app_edition.lower()
    commercial = is_commercial_edition()
    label = "商业版" if commercial else "开源版"
    license_info = plugin.license_public_info() if plugin else None
    return {
        "edition": edition,
        "label": label,
        "features": enabled_features(),
        "license": license_info,
        "commercial_package": plugin is not None,
    }


def menu_item_allowed(path: str) -> bool:
    feature = MENU_FEATURE_MAP.get(path)
    if not feature:
        return True
    return is_feature_enabled(feature)
