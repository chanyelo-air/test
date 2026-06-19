"""权限工单：申请、审批、通过后自动写入资产授权。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.models import (
    AccessRequest,
    AccessRequestStatus,
    App,
    AssetGrant,
    DatabaseInstance,
    GranteeType,
    GrantTargetType,
    Host,
    NotificationType,
    Permission,
    Project,
    ProjectMember,
    RolePermission,
    User,
    UserRole,
)
from app.services.asset_grants import ACTIONS_BY_TARGET, list_grant_resources
from app.services.access_request_notify import notify_access_request_webhook
from app.services.notification_service import create_notification
from app.services.auth_engine import auth_engine

GRANT_DURATIONS: dict[str, tuple[str, timedelta | None]] = {
    "1h": ("1 小时", timedelta(hours=1)),
    "2h": ("2 小时", timedelta(hours=2)),
    "4h": ("4 小时", timedelta(hours=4)),
    "8h": ("8 小时", timedelta(hours=8)),
    "1d": ("1 天", timedelta(days=1)),
    "3d": ("3 天", timedelta(days=3)),
    "7d": ("7 天", timedelta(days=7)),
    "30d": ("30 天", timedelta(days=30)),
    "permanent": ("永久", None),
}


def list_grant_duration_options() -> list[dict]:
    return [{"value": key, "label": label} for key, (label, _) in GRANT_DURATIONS.items()]


def resolve_grant_expires_at(duration: str, *, base: datetime | None = None) -> datetime | None:
    if duration not in GRANT_DURATIONS:
        raise ValueError("无效的授权时长")
    delta = GRANT_DURATIONS[duration][1]
    if delta is None:
        return None
    start = base or datetime.now(timezone.utc)
    return start + delta


def grant_duration_label(duration: str | None) -> str | None:
    if not duration:
        return None
    item = GRANT_DURATIONS.get(duration)
    return item[0] if item else duration


def validate_request_payload(
    db: Session,
    *,
    project_id: int,
    target_host_ids: list[int],
    target_app_ids: list[int],
    target_database_ids: list[int],
    allow_actions: list[str],
    database_allow_actions: list[str],
    reason: str,
) -> None:
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("请填写申请理由")
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise ValueError("项目不存在")
    host_ids = list(dict.fromkeys(target_host_ids or []))
    app_ids = list(dict.fromkeys(target_app_ids or []))
    database_ids = list(dict.fromkeys(target_database_ids or []))
    if not host_ids and not app_ids and not database_ids:
        raise ValueError("请至少选择一台主机、一个应用或一个数据库实例")
    if host_ids:
        allowed = {a["value"] for a in ACTIONS_BY_TARGET["host"]}
        actions = list(dict.fromkeys(allow_actions or []))
        if not actions:
            raise ValueError("已选择主机，请至少选择一项主机操作")
        invalid = [a for a in actions if a not in allowed]
        if invalid:
            raise ValueError(f"不支持的操作: {', '.join(invalid)}")
        hosts = db.query(Host).filter(Host.id.in_(host_ids)).all()
        if len(hosts) != len(host_ids):
            raise ValueError("部分主机不存在")
        for host in hosts:
            if host.project_id != project_id:
                raise ValueError(f"主机 {host.name} 不属于所选项目")
    if app_ids:
        apps = db.query(App).filter(App.id.in_(app_ids)).all()
        if len(apps) != len(app_ids):
            raise ValueError("部分应用不存在")
        for app in apps:
            if app.project_id != project_id:
                raise ValueError(f"应用 {app.name} 不属于所选项目")
    if database_ids:
        allowed_db = {a["value"] for a in ACTIONS_BY_TARGET["database"]}
        db_actions = list(dict.fromkeys(database_allow_actions or []))
        if not db_actions:
            raise ValueError("已选择数据库，请至少选择一项数据库操作")
        invalid = [a for a in db_actions if a not in allowed_db]
        if invalid:
            raise ValueError(f"不支持的数据库操作: {', '.join(invalid)}")
        db_insts = db.query(DatabaseInstance).filter(DatabaseInstance.id.in_(database_ids)).all()
        if len(db_insts) != len(database_ids):
            raise ValueError("部分数据库实例不存在")
        for inst in db_insts:
            if inst.project_id != project_id:
                raise ValueError(f"数据库 {inst.name} 不属于所选项目")


def _merge_grant_actions(existing: AssetGrant, actions: list[str]) -> None:
    merged = list(dict.fromkeys([*(existing.allow_actions or []), *actions]))
    existing.allow_actions = merged


def _upsert_user_grants(
    db: Session,
    *,
    user_id: int,
    target_host_ids: list[int],
    target_app_ids: list[int],
    target_database_ids: list[int],
    allow_actions: list[str],
    database_allow_actions: list[str],
    expires_at: datetime | None,
) -> list[AssetGrant]:
    """为申请人创建或合并资产授权，避免重复记录。"""
    host_actions = list(dict.fromkeys(allow_actions or []))
    db_actions = list(dict.fromkeys(database_allow_actions or []))
    result: list[AssetGrant] = []

    for host_id in target_host_ids:
        grant = (
            db.query(AssetGrant)
            .filter(
                AssetGrant.grantee_type == GranteeType.USER,
                AssetGrant.grantee_id == user_id,
                AssetGrant.target_type == GrantTargetType.HOST,
                AssetGrant.target_host_id == host_id,
            )
            .first()
        )
        if grant:
            _merge_grant_actions(grant, host_actions)
            grant.expires_at = expires_at
            result.append(grant)
        else:
            grant = AssetGrant(
                grantee_type=GranteeType.USER,
                grantee_id=user_id,
                target_type=GrantTargetType.HOST,
                target_host_id=host_id,
                allow_actions=host_actions,
                expires_at=expires_at,
            )
            db.add(grant)
            result.append(grant)

    for app_id in target_app_ids:
        grant = (
            db.query(AssetGrant)
            .filter(
                AssetGrant.grantee_type == GranteeType.USER,
                AssetGrant.grantee_id == user_id,
                AssetGrant.target_type == GrantTargetType.APP,
                AssetGrant.target_app_id == app_id,
            )
            .first()
        )
        if grant:
            grant.expires_at = expires_at
            result.append(grant)
        else:
            grant = AssetGrant(
                grantee_type=GranteeType.USER,
                grantee_id=user_id,
                target_type=GrantTargetType.APP,
                target_app_id=app_id,
                allow_actions=["access"],
                expires_at=expires_at,
            )
            db.add(grant)
            result.append(grant)

    for database_id in target_database_ids:
        grant = (
            db.query(AssetGrant)
            .filter(
                AssetGrant.grantee_type == GranteeType.USER,
                AssetGrant.grantee_id == user_id,
                AssetGrant.target_type == GrantTargetType.DATABASE,
                AssetGrant.target_database_id == database_id,
            )
            .first()
        )
        if grant:
            _merge_grant_actions(grant, db_actions)
            grant.expires_at = expires_at
            result.append(grant)
        else:
            grant = AssetGrant(
                grantee_type=GranteeType.USER,
                grantee_id=user_id,
                target_type=GrantTargetType.DATABASE,
                target_database_id=database_id,
                allow_actions=db_actions,
                expires_at=expires_at,
            )
            db.add(grant)
            result.append(grant)

    db.flush()
    for grant in result:
        db.refresh(grant)
    return result


def _get_approver_user_ids(db: Session) -> list[int]:
    """获取所有拥有 ticket:approve 权限的用户 ID。"""
    perm = db.query(Permission).filter(Permission.code == "ticket:approve").first()
    if not perm:
        return []
    role_ids = [
        r[0] for r in db.query(RolePermission.role_id)
        .filter(RolePermission.permission_id == perm.id)
        .all()
    ]
    if not role_ids:
        return []
    user_ids = [
        r[0] for r in db.query(UserRole.user_id)
        .filter(UserRole.role_id.in_(role_ids))
        .all()
    ]
    return list(set(user_ids))


def create_access_request(
    db: Session,
    *,
    applicant: User,
    project_id: int,
    target_host_ids: list[int],
    target_app_ids: list[int],
    target_database_ids: list[int],
    allow_actions: list[str],
    database_allow_actions: list[str],
    reason: str,
) -> AccessRequest:
    host_ids = list(dict.fromkeys(target_host_ids or []))
    app_ids = list(dict.fromkeys(target_app_ids or []))
    database_ids = list(dict.fromkeys(target_database_ids or []))
    actions = list(dict.fromkeys(allow_actions or []))
    db_actions = list(dict.fromkeys(database_allow_actions or []))
    validate_request_payload(
        db,
        project_id=project_id,
        target_host_ids=host_ids,
        target_app_ids=app_ids,
        target_database_ids=database_ids,
        allow_actions=actions,
        database_allow_actions=db_actions,
        reason=reason,
    )
    req = AccessRequest(
        applicant_id=applicant.id,
        project_id=project_id,
        reason=reason.strip(),
        status=AccessRequestStatus.PENDING,
        target_host_ids=host_ids,
        target_app_ids=app_ids,
        target_database_ids=database_ids,
        allow_actions=actions if host_ids else [],
        database_allow_actions=db_actions if database_ids else [],
    )
    db.add(req)
    db.commit()
    db.refresh(req)
    # 通知所有审批人（包括申请人自己——当申请人也是审批人时仍需可见）
    try:
        for uid in _get_approver_user_ids(db):
            create_notification(
                db, user_id=uid, type=NotificationType.TICKET_PENDING_APPROVAL,
                title="新工单待审批",
                content=f"申请人 {applicant.display_name or applicant.username} 提交了权限申请：{req.reason[:60]}",
                resource_type="access_request", resource_id=req.id,
            )
    except Exception:
        pass
    # Webhook 通知
    try:
        notify_access_request_webhook(db, req, "access_request.pending")
    except Exception:
        pass
    return req


def approve_access_request(
    db: Session,
    *,
    req: AccessRequest,
    approver: User,
    comment: str | None = None,
    duration: str = "1d",
) -> AccessRequest:
    if req.status != AccessRequestStatus.PENDING:
        raise ValueError("工单已处理，无法审批")
    expires_at = resolve_grant_expires_at(duration)
    grants = _upsert_user_grants(
        db,
        user_id=req.applicant_id,
        target_host_ids=req.target_host_ids or [],
        target_app_ids=req.target_app_ids or [],
        target_database_ids=req.target_database_ids or [],
        allow_actions=req.allow_actions or [],
        database_allow_actions=req.database_allow_actions or [],
        expires_at=expires_at,
    )
    req.status = AccessRequestStatus.APPROVED
    req.approver_id = approver.id
    req.approve_comment = (comment or "").strip() or None
    req.grant_duration = duration
    req.grant_expires_at = expires_at
    req.grant_ids = [g.id for g in grants]
    req.resolved_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(req)
    try:
        create_notification(
            db, user_id=req.applicant_id, type=NotificationType.TICKET_APPROVED,
            title="工单已通过", content=f"您的访问权限申请（{req.reason[:60]}）已通过",
            resource_type="access_request", resource_id=req.id,
        )
        notify_access_request_webhook(db, req, "access_request.approved", operator_name=approver.display_name or approver.username)
    except Exception:
        pass
    return req


def reject_access_request(
    db: Session,
    *,
    req: AccessRequest,
    approver: User,
    comment: str | None = None,
) -> AccessRequest:
    if req.status != AccessRequestStatus.PENDING:
        raise ValueError("工单已处理，无法审批")
    req.status = AccessRequestStatus.REJECTED
    req.approver_id = approver.id
    req.approve_comment = (comment or "").strip() or None
    req.resolved_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(req)
    try:
        create_notification(
            db, user_id=req.applicant_id, type=NotificationType.TICKET_REJECTED,
            title="工单已驳回", content=f"您的访问权限申请（{req.reason[:60]}）已被驳回",
            resource_type="access_request", resource_id=req.id,
        )
        notify_access_request_webhook(db, req, "access_request.rejected", operator_name=approver.display_name or approver.username)
    except Exception:
        pass
    return req


def cancel_access_request(db: Session, *, req: AccessRequest, user: User) -> AccessRequest:
    if req.status != AccessRequestStatus.PENDING:
        raise ValueError("仅待审批工单可撤销")
    if req.applicant_id != user.id and not user.is_superuser:
        raise ValueError("只能撤销自己的工单")
    req.status = AccessRequestStatus.CANCELLED
    req.resolved_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(req)
    return req


def _host_label(db: Session, host_id: int) -> str:
    host = db.query(Host).filter(Host.id == host_id).first()
    if not host:
        return f"主机 #{host_id}"
    ip = host.outer_ip or host.inner_ip or host.hostname
    return f"{host.name} ({ip})"


def _app_label(db: Session, app_id: int) -> str:
    app = db.query(App).filter(App.id == app_id).first()
    return app.name if app else f"应用 #{app_id}"


def _database_label(db: Session, database_id: int) -> str:
    inst = db.query(DatabaseInstance).filter(DatabaseInstance.id == database_id).first()
    return inst.name if inst else f"数据库 #{database_id}"


def enrich_access_request(db: Session, req: AccessRequest) -> dict:
    project = db.query(Project).filter(Project.id == req.project_id).first()
    applicant = db.query(User).filter(User.id == req.applicant_id).first()
    approver = db.query(User).filter(User.id == req.approver_id).first() if req.approver_id else None
    host_labels = [_host_label(db, hid) for hid in (req.target_host_ids or [])]
    app_labels = [_app_label(db, aid) for aid in (req.target_app_ids or [])]
    database_labels = [_database_label(db, did) for did in (req.target_database_ids or [])]
    return {
        "id": req.id,
        "applicant_id": req.applicant_id,
        "applicant_name": applicant.username if applicant else None,
        "applicant_display_name": applicant.display_name if applicant else None,
        "project_id": req.project_id,
        "project_name": project.name if project else None,
        "reason": req.reason,
        "status": req.status.value,
        "target_host_ids": req.target_host_ids or [],
        "target_app_ids": req.target_app_ids or [],
        "target_database_ids": req.target_database_ids or [],
        "target_host_labels": host_labels,
        "target_app_labels": app_labels,
        "target_database_labels": database_labels,
        "allow_actions": req.allow_actions or [],
        "database_allow_actions": req.database_allow_actions or [],
        "approver_id": req.approver_id,
        "approver_name": approver.username if approver else None,
        "approve_comment": req.approve_comment,
        "grant_duration": req.grant_duration,
        "grant_duration_label": grant_duration_label(req.grant_duration),
        "grant_expires_at": req.grant_expires_at,
        "grant_ids": req.grant_ids or [],
        "created_at": req.created_at,
        "updated_at": req.updated_at,
        "resolved_at": req.resolved_at,
    }


def list_request_projects(db: Session, user: User) -> list[Project]:
    q = db.query(Project).filter(Project.is_active.is_(True))
    if not user.is_superuser:
        member_ids = [
            row[0]
            for row in db.query(ProjectMember.project_id)
            .filter(ProjectMember.user_id == user.id)
            .all()
        ]
        if not member_ids:
            return []
        q = q.filter(Project.id.in_(member_ids))
    return q.order_by(Project.name).all()


def get_request_resources(db: Session, project_id: int, user: User) -> dict:
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise ValueError("项目不存在")
    if not user.is_superuser and not auth_engine.is_project_member(db, user, project_id):
        raise ValueError("无权访问该项目资源")
    return list_grant_resources(db, project_id)
