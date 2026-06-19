"""统一操作审计写入与动作字典。"""

from __future__ import annotations

from typing import Any

from fastapi import Request
from sqlalchemy.orm import Session

from app.models import AuditLog
from app.services.system_settings_service import SECRET_KEYS

ACTION_LABELS: dict[str, str] = {
    "auth:login": "用户登录",
    "auth:login_failed": "登录失败",
    "auth:logout": "用户退出",
    "auth:profile_update": "更新个人资料",
    "auth:password_change": "修改密码",
    "rbac:user_create": "创建用户",
    "rbac:user_update": "更新用户",
    "rbac:user_delete": "删除用户",
    "rbac:role_create": "创建角色",
    "rbac:role_update": "更新角色",
    "rbac:role_delete": "删除角色",
    "settings:update": "更新全局配置",
    "pipeline:trigger": "触发发布",
    "pipeline:approve": "审批通过发布",
    "pipeline:reject": "驳回发布",
    "pipeline:cancel": "取消发布",
    "pipeline:rollback": "回滚发布",
    "job:trigger": "触发批量作业",
    "job:blocked": "作业被危险规则拦截",
    "terminal:connect": "终端连接",
    "terminal:disconnect": "终端断开",
    "terminal:command": "终端命令",
    "terminal:blocked": "终端命令被拦截",
    "sftp:upload": "SFTP 上传",
    "sftp:download": "SFTP 下载",
    "sftp:mkdir": "SFTP 创建目录",
    "sftp:delete": "SFTP 删除",
    "sftp:rename": "SFTP 重命名",
    "sftp:write": "SFTP 写入",
    "cmdb:node_create": "创建 CMDB 目录",
    "cmdb:node_update": "更新 CMDB 目录",
    "cmdb:node_delete": "删除 CMDB 目录",
    "cmdb:host_create": "创建主机",
    "cmdb:host_update": "更新主机",
    "cmdb:host_move": "移动主机",
    "cmdb:host_delete": "删除主机",
    "cmdb:host_import": "导入主机",
    "credential:create": "创建凭证",
    "credential:update": "更新凭证",
    "credential:delete": "删除凭证",
    "credential:copy": "复制凭证",
    "registry:create": "创建仓库密钥",
    "registry:update": "更新仓库密钥",
    "registry:delete": "删除仓库密钥",
    "registry:copy": "复制仓库密钥",
    "asset_grant:create": "创建资产授权",
    "asset_grant:create_batch": "批量创建资产授权",
    "asset_grant:delete": "删除资产授权",
    "cloud_sync:rule_create": "创建云同步规则",
    "cloud_sync:rule_update": "更新云同步规则",
    "cloud_sync:rule_delete": "删除云同步规则",
    "cloud_sync:run": "执行云同步",
    "cloud_sync:sync": "手动云主机同步",
    "project:create": "创建项目",
    "project:update": "更新项目",
    "project:delete": "删除项目",
    "project:member_add": "添加项目成员",
    "app:create": "创建应用",
    "app:update": "更新应用",
    "app:delete": "删除应用",
    "app:copy": "复制应用",
    "app_env:create": "创建任务环境",
    "app_env:update": "更新任务环境",
    "app_env:copy": "复制任务环境",
    "app_env:delete": "删除任务环境",
    "database:create": "创建数据库实例",
    "database:update": "更新数据库实例",
    "database:move": "移动数据库实例",
    "database:delete": "删除数据库实例",
    "database:probe": "测试数据库连接",
    "database:query": "执行 SQL 查询",
    "sql_ticket:submit": "提交 SQL 工单",
    "sql_ticket:approve": "审批 SQL 工单",
    "sql_ticket:reject": "驳回 SQL 工单",
    "sql_ticket:execute": "执行 SQL 工单",
}

_SENSITIVE_DETAIL_KEYS = frozenset(
    {
        "password",
        "current_password",
        "new_password",
        "hashed_password",
        "secret",
        "token",
        "api_key",
    }
) | SECRET_KEYS


def action_label(action: str) -> str:
    return ACTION_LABELS.get(action, action)


def client_ip(request: Request | None) -> str | None:
    if not request or not request.client:
        return None
    return request.client.host


def sanitize_detail_for_storage(detail: dict[str, Any] | None) -> dict[str, Any] | None:
    if not detail:
        return detail
    sanitized: dict[str, Any] = {}
    for key, value in detail.items():
        if key in _SENSITIVE_DETAIL_KEYS:
            sanitized[key] = "***"
        elif isinstance(value, dict):
            sanitized[key] = sanitize_detail_for_storage(value)
        else:
            sanitized[key] = value
    return sanitized


def record_audit(
    db: Session,
    *,
    user_id: int | None,
    action: str,
    resource_type: str | None = None,
    resource_id: str | None = None,
    project_id: int | None = None,
    host_id: int | None = None,
    detail: dict[str, Any] | None = None,
    ip_address: str | None = None,
    actor_username: str | None = None,
    commit: bool = True,
) -> AuditLog:
    stored_detail = dict(detail or {})
    if actor_username:
        stored_detail.setdefault("actor_username", actor_username)
    log = AuditLog(
        user_id=user_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        project_id=project_id,
        host_id=host_id,
        detail=sanitize_detail_for_storage(stored_detail),
        ip_address=ip_address,
    )
    db.add(log)
    if commit:
        db.commit()
    return log


def record_audit_standalone(
    *,
    user_id: int | None,
    action: str,
    resource_type: str | None = None,
    resource_id: str | None = None,
    project_id: int | None = None,
    host_id: int | None = None,
    detail: dict[str, Any] | None = None,
    ip_address: str | None = None,
    actor_username: str | None = None,
) -> None:
    """后台线程 / WebSocket 等无请求 Session 时使用。"""
    from app.core.database import SessionLocal

    db = SessionLocal()
    try:
        record_audit(
            db,
            user_id=user_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            project_id=project_id,
            host_id=host_id,
            detail=detail,
            ip_address=ip_address,
            actor_username=actor_username,
            commit=True,
        )
    finally:
        db.close()
