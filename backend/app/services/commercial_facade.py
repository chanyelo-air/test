"""商业能力门面：开源核心通过插件调用闭源包，无插件时使用安全降级行为。"""

from __future__ import annotations

from typing import Any, Type

SessionCastRecorder: Type[Any] | None = None

try:
    from opsplatform_commercial.services.session_cast_recorder import (
        SessionCastRecorder as _SessionCastRecorder,
    )

    SessionCastRecorder = _SessionCastRecorder
except ImportError:
    pass


def check_dangerous_command(command: str, scope: str = "webssh") -> tuple[bool, str | None]:
    from app.core.plugins import get_commercial_plugin

    plugin = get_commercial_plugin()
    if plugin and plugin.is_feature_enabled("dangerous_rules"):
        from opsplatform_commercial.services.terminal_guard import check_dangerous_command as _check

        return _check(command, scope=scope)
    return False, None


def check_script_dangerous(script: str, scope: str = "job") -> tuple[bool, str | None, int | None]:
    from app.core.plugins import get_commercial_plugin

    plugin = get_commercial_plugin()
    if plugin and plugin.is_feature_enabled("dangerous_rules"):
        from opsplatform_commercial.services.terminal_guard import check_script_dangerous as _check

        return _check(script, scope=scope)
    return False, None, None


def list_dangerous_patterns(db) -> list:
    from app.core.plugins import get_commercial_plugin

    plugin = get_commercial_plugin()
    if plugin and plugin.is_feature_enabled("dangerous_rules"):
        from opsplatform_commercial.services.terminal_guard import list_dangerous_patterns as _list

        return _list(db)
    return []


def start_session_record(db, user_id: int, host_id: int, ip_address: str | None):
    from app.core.edition import is_feature_enabled
    from app.core.plugins import get_commercial_plugin

    if not is_feature_enabled("session_recordings"):
        return None
    plugin = get_commercial_plugin()
    if not plugin or not plugin.is_active():
        return None
    from opsplatform_commercial.services.security import security_service

    return security_service.start_session_record(db, user_id, host_id, ip_address)


def end_session_record(db, record_id: int, status: str = "closed") -> None:
    from app.core.plugins import get_commercial_plugin

    plugin = get_commercial_plugin()
    if not plugin or not plugin.is_active():
        return
    from opsplatform_commercial.services.security import security_service

    security_service.end_session_record(db, record_id, status=status)


def prune_retention(db) -> bool:
    """执行审计/录像保留策略；有变更时返回 True。"""
    from app.core.plugins import get_commercial_plugin

    plugin = get_commercial_plugin()
    if not plugin or not plugin.is_feature_enabled("retention"):
        return False
    from opsplatform_commercial.services.retention import prune_all_retention

    return any(prune_all_retention(db).values())


def get_pipeline_approval():
    from app.core.plugins import get_commercial_plugin

    plugin = get_commercial_plugin()
    if plugin and plugin.is_active():
        return plugin.get_pipeline_approval_module()
    return None


try:
    from opsplatform_commercial.services.pipeline_approval import PipelineApprovalError
except ImportError:

    class PipelineApprovalError(Exception):
        pass


def app_requires_approval(app) -> bool:
    mod = get_pipeline_approval()
    if not mod:
        return False
    return mod.app_requires_approval(app)


def ensure_approval_ready(db, app) -> None:
    mod = get_pipeline_approval()
    if not mod:
        return
    mod.ensure_approval_ready(db, app)


def assign_verification_code(db, run):
    mod = get_pipeline_approval()
    if not mod:
        raise PipelineApprovalError("发布审批为商业版功能")
    return mod.assign_verification_code(db, run)


def send_approval_webhook(db, run, code) -> None:
    mod = get_pipeline_approval()
    if not mod:
        raise PipelineApprovalError("发布审批为商业版功能")
    mod.send_approval_webhook(db, run, code)


def verify_run_approval_code(run, code) -> None:
    mod = get_pipeline_approval()
    if not mod:
        raise PipelineApprovalError("发布审批为商业版功能")
    mod.verify_run_approval_code(run, code)
