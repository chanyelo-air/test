"""权限工单：申请、审批、通过后自动写入资产授权。"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models import (
    AccessRequest,
    AccessRequestStatus,
    App,
    AssetGrant,
    GranteeType,
    GrantTargetType,
    Host,
    Project,
    User,
)
from app.services.asset_grants import ACTIONS_BY_TARGET, list_grant_resources


def validate_request_payload(
    db: Session,
    *,
    project_id: int,
    target_host_ids: list[int],
    target_app_ids: list[int],
    allow_actions: list[str],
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
    if not host_ids and not app_ids:
        raise ValueError("请至少选择一台主机或一个应用")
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


def _merge_grant_actions(existing: AssetGrant, actions: list[str]) -> None:
    merged = list(dict.fromkeys([*(existing.allow_actions or []), *actions]))
    existing.allow_actions = merged


def _upsert_user_grants(
    db: Session,
    *,
    user_id: int,
    target_host_ids: list[int],
    target_app_ids: list[int],
    allow_actions: list[str],
) -> list[AssetGrant]:
    """为申请人创建或合并资产授权，避免重复记录。"""
    host_actions = list(dict.fromkeys(allow_actions or []))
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
            result.append(grant)
        else:
            grant = AssetGrant(
                grantee_type=GranteeType.USER,
                grantee_id=user_id,
                target_type=GrantTargetType.HOST,
                target_host_id=host_id,
                allow_actions=host_actions,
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
            result.append(grant)
        else:
            grant = AssetGrant(
                grantee_type=GranteeType.USER,
                grantee_id=user_id,
                target_type=GrantTargetType.APP,
                target_app_id=app_id,
                allow_actions=["access"],
            )
            db.add(grant)
            result.append(grant)

    db.flush()
    for grant in result:
        db.refresh(grant)
    return result


def create_access_request(
    db: Session,
    *,
    applicant: User,
    project_id: int,
    target_host_ids: list[int],
    target_app_ids: list[int],
    allow_actions: list[str],
    reason: str,
) -> AccessRequest:
    host_ids = list(dict.fromkeys(target_host_ids or []))
    app_ids = list(dict.fromkeys(target_app_ids or []))
    actions = list(dict.fromkeys(allow_actions or []))
    validate_request_payload(
        db,
        project_id=project_id,
        target_host_ids=host_ids,
        target_app_ids=app_ids,
        allow_actions=actions,
        reason=reason,
    )
    req = AccessRequest(
        applicant_id=applicant.id,
        project_id=project_id,
        reason=reason.strip(),
        status=AccessRequestStatus.PENDING,
        target_host_ids=host_ids,
        target_app_ids=app_ids,
        allow_actions=actions if host_ids else [],
    )
    db.add(req)
    db.commit()
    db.refresh(req)
    return req


def approve_access_request(
    db: Session,
    *,
    req: AccessRequest,
    approver: User,
    comment: str | None = None,
) -> AccessRequest:
    if req.status != AccessRequestStatus.PENDING:
        raise ValueError("工单已处理，无法审批")
    grants = _upsert_user_grants(
        db,
        user_id=req.applicant_id,
        target_host_ids=req.target_host_ids or [],
        target_app_ids=req.target_app_ids or [],
        allow_actions=req.allow_actions or [],
    )
    req.status = AccessRequestStatus.APPROVED
    req.approver_id = approver.id
    req.approve_comment = (comment or "").strip() or None
    req.grant_ids = [g.id for g in grants]
    req.resolved_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(req)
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


def enrich_access_request(db: Session, req: AccessRequest) -> dict:
    project = db.query(Project).filter(Project.id == req.project_id).first()
    applicant = db.query(User).filter(User.id == req.applicant_id).first()
    approver = db.query(User).filter(User.id == req.approver_id).first() if req.approver_id else None
    host_labels = [_host_label(db, hid) for hid in (req.target_host_ids or [])]
    app_labels = [_app_label(db, aid) for aid in (req.target_app_ids or [])]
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
        "target_host_labels": host_labels,
        "target_app_labels": app_labels,
        "allow_actions": req.allow_actions or [],
        "approver_id": req.approver_id,
        "approver_name": approver.username if approver else None,
        "approve_comment": req.approve_comment,
        "grant_ids": req.grant_ids or [],
        "created_at": req.created_at,
        "updated_at": req.updated_at,
        "resolved_at": req.resolved_at,
    }


def list_request_projects(db: Session) -> list[Project]:
    return db.query(Project).filter(Project.is_active.is_(True)).order_by(Project.name).all()


def get_request_resources(db: Session, project_id: int) -> dict:
    return list_grant_resources(db, project_id)
