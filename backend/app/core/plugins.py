"""商业版插件加载（开源核心仅保留接口，不含 License 与商业逻辑）。"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from opsplatform_commercial.plugin import CommercialPlugin

logger = logging.getLogger(__name__)

_plugin: "CommercialPlugin | None" = None
_initialized: bool = False


def get_commercial_plugin() -> "CommercialPlugin | None":
    return _plugin


def init_commercial_plugin() -> "CommercialPlugin | None":
    """启动时加载商业包；商业版配置下校验 License。"""
    global _plugin, _initialized
    if _initialized:
        return _plugin
    _initialized = True

    from app.core.config import settings

    wants_commercial = settings.app_edition.lower() not in ("opensource", "oss", "community")
    if not wants_commercial:
        return None

    try:
        from opsplatform_commercial.plugin import CommercialPlugin

        _plugin = CommercialPlugin()
        _plugin.validate_startup()
        logger.info("已加载商业版扩展包 opsplatform-commercial")
        return _plugin
    except ImportError as exc:
        from app.core.config import settings as s

        is_prod = s.app_env.lower() in ("production", "prod")
        msg = (
            "商业版需安装闭源扩展包: pip install ./commercial/opsplatform-commercial\n"
            f"导入失败: {exc}"
        )
        if is_prod:
            raise RuntimeError(msg) from exc
        if s.license_dev_skip:
            logger.warning("%s（LICENSE_DEV_SKIP 已启用，商业功能不可用）", msg)
            return None
        raise RuntimeError(msg) from exc


def register_plugin_routers(api_router: Any) -> None:
    plugin = get_commercial_plugin()
    if plugin:
        plugin.register_routers(api_router)


def commercial_feature_enabled(feature: str) -> bool:
    plugin = get_commercial_plugin()
    if not plugin:
        return False
    return plugin.is_feature_enabled(feature)


def commercial_is_active() -> bool:
    plugin = get_commercial_plugin()
    return plugin is not None and plugin.is_active()


def action_matches(granted: set[str], required: str) -> bool:
    plugin = get_commercial_plugin()
    if plugin:
        return plugin.action_matches(granted, required)
    return required in granted


def load_user_grants(db, user) -> list:
    plugin = get_commercial_plugin()
    if plugin and plugin.is_active():
        return plugin.load_user_grants(db, user)
    return []
