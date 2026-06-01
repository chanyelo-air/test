"""商业版插件：License、路由、企业功能。"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter
from sqlalchemy.orm import Session

from opsplatform_commercial import features
from opsplatform_commercial import license as license_mod
from opsplatform_commercial.services import asset_grants as grant_svc
from opsplatform_commercial.services import ldap as ldap_svc
from opsplatform_commercial.services import pipeline_approval as approval_svc
from opsplatform_commercial.services import retention as retention_svc
from opsplatform_commercial.services import terminal_guard as guard_svc

logger = logging.getLogger(__name__)


class CommercialPlugin:
    """开源核心通过本插件挂载商业能力（须有效 License）。"""

    def validate_startup(self) -> None:
        license_mod.validate_startup_license()

    def is_active(self) -> bool:
        if license_mod.is_license_active():
            return True
        from app.core.config import settings

        is_prod = settings.app_env.lower() in ("production", "prod")
        return not is_prod and bool(settings.license_dev_skip)

    def is_feature_enabled(self, feature: str) -> bool:
        if feature not in features.COMMERCIAL_FEATURES:
            return True
        if not self.is_active():
            return False
        info = license_mod.get_validated_license()
        if not info:
            return True
        if "*" in info.features:
            return True
        return feature in info.features

    def enabled_features(self) -> dict[str, bool]:
        return {name: self.is_feature_enabled(name) for name in sorted(features.COMMERCIAL_FEATURES)}

    def license_public_info(self) -> dict[str, Any] | None:
        return license_mod.license_public_info()

    def action_matches(self, granted: set[str], required: str) -> bool:
        return grant_svc.action_matches(granted, required)

    def load_user_grants(self, db: Session, user) -> list:
        return grant_svc.load_grants_for_user(db, user)

    def authenticate_ldap(self, db: Session, username: str, password: str):
        if not self.is_feature_enabled("ldap"):
            return None
        return ldap_svc.ldap_service.authenticate(db, username, password)

    def app_requires_approval(self, app) -> bool:
        if not self.is_feature_enabled("pipeline_approval"):
            return False
        return approval_svc.app_requires_approval(app)

    def get_pipeline_approval_module(self):
        return approval_svc

    def on_startup(self, db: Session) -> None:
        if self.is_feature_enabled("dangerous_rules"):
            guard_svc.seed_default_rules(db)
        if self.is_feature_enabled("retention"):
            if any(retention_svc.prune_all_retention(db).values()):
                db.commit()

    def should_record_terminal_session(self) -> bool:
        return self.is_feature_enabled("session_recordings")

    def register_routers(self, api_router: APIRouter) -> None:
        from opsplatform_commercial.routers import get_commercial_routers

        for router in get_commercial_routers():
            api_router.include_router(router)

    def menu_extras(self) -> list:
        return []
