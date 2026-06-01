"""商业版路由依赖。"""

from fastapi import HTTPException, status

from app.core.plugins import get_commercial_plugin


def require_commercial_active() -> None:
    plugin = get_commercial_plugin()
    if not plugin or not plugin.is_active():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="商业版 License 无效或未安装 opsplatform-commercial",
        )


def require_commercial_feature(feature: str):
    def checker() -> None:
        plugin = get_commercial_plugin()
        if not plugin or not plugin.is_feature_enabled(feature):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="当前 License 未包含此商业功能",
            )

    return checker
