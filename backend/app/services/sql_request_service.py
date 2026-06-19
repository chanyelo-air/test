"""SQL 变更工单：DML 审批、定时执行、平台代执行。"""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.models import (
    DatabaseInstance,
    NotificationType,
    Permission,
    Project,
    ProjectMember,
    RolePermission,
    SqlChangeRequest,
    SqlChangeRequestStatus,
    SqlChangeRiskLevel,
    User,
    UserRole,
)
from app.services.auth_engine import auth_engine
from app.services.database_query_policy import (
    is_delete_query,
    is_dml_write_query,
    split_sql_statements,
)
from app.services.database_service import DatabaseError, execute_query, resolve_effective_db_name
from app.services.notification_service import create_notification
from app.services.sql_request_notify import notify_sql_request_webhook

logger = logging.getLogger(__name__)

MAX_SQL_TEXT_BYTES = 65536
MAX_SCHEDULE_DAYS = 30
SUPPORTED_DB_TYPES = frozenset({"mysql", "postgresql"})


def instance_requires_sql_ticket(instance: DatabaseInstance) -> bool:
    extra = instance.extra_params or {}
    return bool(extra.get("sql_change_requires_ticket"))


def must_use_sql_ticket(db: Session, user: User, instance: DatabaseInstance) -> bool:
    """是否必须通过 SQL 工单执行写操作。"""
    if user.is_superuser:
        return False
    if instance.db_type not in SUPPORTED_DB_TYPES:
        return False
    if instance_requires_sql_ticket(instance):
        return True
    if auth_engine.can_edit_database(db, user, instance.id):
        return False
    if auth_engine.can_query_database(db, user, instance.id):
        return True
    return False


def classify_risk(sql_text: str, db_type: str) -> SqlChangeRiskLevel:
    stmts = split_sql_statements(sql_text)
    if len(stmts) > 1:
        return SqlChangeRiskLevel.BATCH
    if any(is_delete_query(stmt, db_type) for stmt in stmts):
        return SqlChangeRiskLevel.DELETE
    return SqlChangeRiskLevel.DML


def validate_sql_payload(sql_text: str, db_type: str) -> list[str]:
    text = (sql_text or "").strip()
    if not text:
        raise ValueError("SQL 不能为空")
    if len(text.encode("utf-8")) > MAX_SQL_TEXT_BYTES:
        raise ValueError(f"SQL 内容过大（上限 {MAX_SQL_TEXT_BYTES // 1024} KB）")
    if db_type not in SUPPORTED_DB_TYPES:
        raise ValueError("SQL 工单仅支持 MySQL / PostgreSQL")
    stmts = split_sql_statements(text)
    if not stmts:
        raise ValueError("SQL 不能为空")
    for stmt in stmts:
        if not is_dml_write_query(stmt, db_type):
            raise ValueError("仅支持 DML（INSERT / UPDATE / DELETE / REPLACE）")
    return stmts


def validate_execute_at(execute_at: datetime | None) -> datetime | None:
    if execute_at is None:
        return None
    now = datetime.now(timezone.utc)
    if execute_at.tzinfo is None:
        execute_at = execute_at.replace(tzinfo=timezone.utc)
    if execute_at <= now:
        raise ValueError("计划执行时间须晚于当前时间")
    if execute_at > now + timedelta(days=MAX_SCHEDULE_DAYS):
        raise ValueError(f"计划执行时间不能超过 {MAX_SCHEDULE_DAYS} 天")
    return execute_at


def resolve_target_instance_ids(ticket: SqlChangeRequest) -> list[int]:
    batch = list(dict.fromkeys(ticket.batch_instance_ids or []))
    if batch:
        return batch
    return [ticket.instance_id]


def _get_approver_user_ids(db: Session) -> list[int]:
    perm = db.query(Permission).filter(Permission.code == "sql_ticket:approve").first()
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


def _notify_approvers(db: Session, ticket: SqlChangeRequest, applicant: User) -> None:
    for uid in _get_approver_user_ids(db):
        create_notification(
            db,
            user_id=uid,
            type=NotificationType.SQL_TICKET_PENDING,
            title="新 SQL 工单待审批",
            content=f"{applicant.display_name or applicant.username} 提交了 SQL 变更：{ticket.reason[:60]}",
            resource_type="sql_change_request",
            resource_id=ticket.id,
        )


def create_sql_request(
    db: Session,
    *,
    applicant: User,
    project_id: int,
    instance_id: int,
    db_name: str | None,
    sql_text: str,
    reason: str,
    rollback_sql: str | None = None,
    batch_instance_ids: list[int] | None = None,
    execute_at: datetime | None = None,
    source: str = "ticket_page",
) -> SqlChangeRequest:
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("请填写申请理由")

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise ValueError("项目不存在")

    inst = db.query(DatabaseInstance).filter(DatabaseInstance.id == instance_id).first()
    if not inst:
        raise ValueError("数据库实例不存在")
    if inst.project_id != project_id:
        raise ValueError("实例不属于所选项目")

    validate_sql_payload(sql_text, inst.db_type)
    execute_at = validate_execute_at(execute_at)

    batch_ids = list(dict.fromkeys(batch_instance_ids or []))
    if batch_ids:
        if instance_id not in batch_ids:
            batch_ids.insert(0, instance_id)
        others = db.query(DatabaseInstance).filter(DatabaseInstance.id.in_(batch_ids)).all()
        if len(others) != len(batch_ids):
            raise ValueError("部分批量实例不存在")
        for other in others:
            if other.project_id != project_id:
                raise ValueError(f"实例 {other.name} 不属于所选项目")
            if other.db_type not in SUPPORTED_DB_TYPES:
                raise ValueError(f"实例 {other.name} 不支持 SQL 工单")
            validate_sql_payload(sql_text, other.db_type)

    if not applicant.is_superuser and not auth_engine.is_project_member(db, applicant, project_id):
        raise ValueError("无权访问该项目")
    if not auth_engine.can_query_database(db, applicant, instance_id):
        raise ValueError("无权对该实例提交 SQL 工单")

    rollback = (rollback_sql or "").strip() or None
    if rollback:
        validate_sql_payload(rollback, inst.db_type)

    ticket = SqlChangeRequest(
        applicant_id=applicant.id,
        project_id=project_id,
        instance_id=instance_id,
        batch_instance_ids=batch_ids,
        db_name=(db_name or "").strip() or None,
        sql_text=sql_text.strip(),
        rollback_sql=rollback,
        reason=reason,
        risk_level=classify_risk(sql_text, inst.db_type),
        status=SqlChangeRequestStatus.PENDING,
        source=source or "ticket_page",
        execute_at=execute_at,
    )
    db.add(ticket)
    db.commit()
    db.refresh(ticket)
    try:
        _notify_approvers(db, ticket, applicant)
        notify_sql_request_webhook(db, ticket, "sql_request.pending")
    except Exception:
        logger.exception("sql ticket notify failed ticket=%s", ticket.id)
    return ticket


def build_sql_preview(db: Session, ticket: SqlChangeRequest) -> dict[str, Any]:
    inst = db.query(DatabaseInstance).filter(DatabaseInstance.id == ticket.instance_id).first()
    if not inst:
        raise ValueError("实例不存在")
    stmts = split_sql_statements(ticket.sql_text)
    previews: list[dict[str, Any]] = []
    for idx, stmt in enumerate(stmts, start=1):
        item: dict[str, Any] = {"index": idx, "sql": stmt[:2000]}
        try:
            explain_sql = f"EXPLAIN {stmt}"
            result = execute_query(
                db, inst, explain_sql, user_id=None, page=1, page_size=100,
                db_name_override=ticket.db_name,
            )
            if result.get("success"):
                item["explain"] = {
                    "columns": result.get("columns") or [],
                    "rows": result.get("rows") or [],
                    "row_count": result.get("row_count", 0),
                }
            else:
                item["error"] = result.get("error") or "EXPLAIN 失败"
        except DatabaseError as exc:
            item["error"] = str(exc)
        except Exception as exc:
            item["error"] = str(exc)
        previews.append(item)
    payload = {
        "statements": previews,
        "risk_level": ticket.risk_level.value,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    ticket.preview_result = payload
    db.commit()
    return payload


def _execute_on_instance(
    db: Session,
    *,
    instance: DatabaseInstance,
    sql_text: str,
    db_name_override: str | None,
    applicant_id: int,
) -> dict[str, Any]:
    effective_db = db_name_override or resolve_effective_db_name(instance, applicant_id)
    stmts = split_sql_statements(sql_text)
    stmt_results: list[dict[str, Any]] = []
    total_affected = 0
    for stmt in stmts:
        result = execute_query(
            db,
            instance,
            stmt,
            user_id=None,
            page=1,
            page_size=100,
            db_name_override=db_name_override,
        )
        entry = {
            "sql_preview": stmt[:500],
            "success": bool(result.get("success")),
            "query_type": result.get("query_type"),
            "affected_rows": result.get("affected_rows"),
            "duration_ms": result.get("duration_ms"),
            "message": result.get("message"),
            "error": result.get("error"),
        }
        stmt_results.append(entry)
        if not entry["success"]:
            return {
                "success": False,
                "instance_id": instance.id,
                "instance_name": instance.name,
                "db_name": effective_db,
                "statements": stmt_results,
                "error": entry["error"] or "执行失败",
            }
        if entry.get("affected_rows"):
            total_affected += int(entry["affected_rows"])
    return {
        "success": True,
        "instance_id": instance.id,
        "instance_name": instance.name,
        "db_name": effective_db,
        "statements": stmt_results,
        "total_affected_rows": total_affected,
    }


def execute_sql_ticket(db: Session, ticket: SqlChangeRequest) -> dict[str, Any]:
    sql_hash = hashlib.sha256(ticket.sql_text.encode("utf-8")).hexdigest()
    target_ids = resolve_target_instance_ids(ticket)
    instances = {
        i.id: i
        for i in db.query(DatabaseInstance).filter(DatabaseInstance.id.in_(target_ids)).all()
    }
    missing = [i for i in target_ids if i not in instances]
    if missing:
        raise ValueError(f"实例不存在: {missing}")

    results: list[dict[str, Any]] = []
    for iid in target_ids:
        inst = instances[iid]
        validate_sql_payload(ticket.sql_text, inst.db_type)
        results.append(
            _execute_on_instance(
                db,
                instance=inst,
                sql_text=ticket.sql_text,
                db_name_override=ticket.db_name,
                applicant_id=ticket.applicant_id,
            )
        )
        if not results[-1]["success"]:
            payload = {
                "success": False,
                "sql_hash": sql_hash,
                "instances": results,
                "error": results[-1].get("error"),
            }
            ticket.execution_result = payload
            ticket.status = SqlChangeRequestStatus.FAILED
            ticket.executed_at = datetime.now(timezone.utc)
            ticket.resolved_at = ticket.executed_at
            db.commit()
            return payload

    payload = {
        "success": True,
        "sql_hash": sql_hash,
        "instances": results,
        "total_affected_rows": sum(r.get("total_affected_rows") or 0 for r in results),
    }
    ticket.execution_result = payload
    ticket.status = SqlChangeRequestStatus.EXECUTED
    ticket.executed_at = datetime.now(timezone.utc)
    ticket.resolved_at = ticket.executed_at
    db.commit()
    return payload


def approve_sql_request(
    db: Session,
    *,
    ticket: SqlChangeRequest,
    approver: User,
    comment: str | None = None,
    delete_confirmed: bool = False,
) -> SqlChangeRequest:
    if ticket.status != SqlChangeRequestStatus.PENDING:
        raise ValueError("工单已处理，无法审批")
    if ticket.risk_level == SqlChangeRiskLevel.DELETE and not delete_confirmed:
        raise ValueError("DELETE 语句须审批人确认影响范围后再通过")

    ticket.approver_id = approver.id
    ticket.approve_comment = (comment or "").strip() or None
    ticket.delete_confirmed = delete_confirmed
    now = datetime.now(timezone.utc)

    if ticket.execute_at and ticket.execute_at > now:
        ticket.status = SqlChangeRequestStatus.SCHEDULED
        ticket.resolved_at = None
        db.commit()
        db.refresh(ticket)
        try:
            create_notification(
                db,
                user_id=ticket.applicant_id,
                type=NotificationType.SQL_TICKET_EXECUTED,
                title="SQL 工单已批准",
                content=f"您的 SQL 变更（{ticket.reason[:60]}）已批准，将于计划时间执行",
                resource_type="sql_change_request",
                resource_id=ticket.id,
            )
            notify_sql_request_webhook(
                db, ticket, "sql_request.scheduled", operator_name=approver.display_name or approver.username,
            )
        except Exception:
            pass
        return ticket

    ticket.execute_at = None
    db.flush()
    result = execute_sql_ticket(db, ticket)
    db.refresh(ticket)
    try:
        if result.get("success"):
            create_notification(
                db,
                user_id=ticket.applicant_id,
                type=NotificationType.SQL_TICKET_EXECUTED,
                title="SQL 工单已执行",
                content=f"您的 SQL 变更（{ticket.reason[:60]}）已执行成功",
                resource_type="sql_change_request",
                resource_id=ticket.id,
            )
            notify_sql_request_webhook(
                db, ticket, "sql_request.executed", operator_name=approver.display_name or approver.username,
            )
        else:
            create_notification(
                db,
                user_id=ticket.applicant_id,
                type=NotificationType.SQL_TICKET_FAILED,
                title="SQL 工单执行失败",
                content=f"您的 SQL 变更（{ticket.reason[:60]}）执行失败：{(result.get('error') or '')[:80]}",
                resource_type="sql_change_request",
                resource_id=ticket.id,
            )
            notify_sql_request_webhook(
                db, ticket, "sql_request.failed", operator_name=approver.display_name or approver.username,
            )
    except Exception:
        pass
    return ticket


def reject_sql_request(
    db: Session,
    *,
    ticket: SqlChangeRequest,
    approver: User,
    comment: str | None = None,
) -> SqlChangeRequest:
    if ticket.status != SqlChangeRequestStatus.PENDING:
        raise ValueError("工单已处理，无法审批")
    ticket.status = SqlChangeRequestStatus.REJECTED
    ticket.approver_id = approver.id
    ticket.approve_comment = (comment or "").strip() or None
    ticket.resolved_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(ticket)
    try:
        create_notification(
            db,
            user_id=ticket.applicant_id,
            type=NotificationType.SQL_TICKET_REJECTED,
            title="SQL 工单已驳回",
            content=f"您的 SQL 变更（{ticket.reason[:60]}）已被驳回",
            resource_type="sql_change_request",
            resource_id=ticket.id,
        )
        notify_sql_request_webhook(
            db, ticket, "sql_request.rejected", operator_name=approver.display_name or approver.username,
        )
    except Exception:
        pass
    return ticket


def cancel_sql_request(db: Session, *, ticket: SqlChangeRequest, user: User) -> SqlChangeRequest:
    if ticket.status not in (SqlChangeRequestStatus.PENDING, SqlChangeRequestStatus.SCHEDULED):
        raise ValueError("仅待审批或待执行工单可撤销")
    if ticket.applicant_id != user.id and not user.is_superuser:
        raise ValueError("只能撤销自己的工单")
    ticket.status = SqlChangeRequestStatus.CANCELLED
    ticket.resolved_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(ticket)
    return ticket


def run_due_sql_tickets(db: Session) -> int:
    now = datetime.now(timezone.utc)
    tickets = (
        db.query(SqlChangeRequest)
        .filter(
            SqlChangeRequest.status == SqlChangeRequestStatus.SCHEDULED,
            SqlChangeRequest.execute_at.isnot(None),
            SqlChangeRequest.execute_at <= now,
        )
        .order_by(SqlChangeRequest.id.asc())
        .all()
    )
    count = 0
    for ticket in tickets:
        try:
            result = execute_sql_ticket(db, ticket)
            db.refresh(ticket)
            if result.get("success"):
                create_notification(
                    db,
                    user_id=ticket.applicant_id,
                    type=NotificationType.SQL_TICKET_EXECUTED,
                    title="SQL 工单已执行",
                    content=f"您的 SQL 变更（{ticket.reason[:60]}）已按计划执行",
                    resource_type="sql_change_request",
                    resource_id=ticket.id,
                )
                notify_sql_request_webhook(db, ticket, "sql_request.executed")
            else:
                create_notification(
                    db,
                    user_id=ticket.applicant_id,
                    type=NotificationType.SQL_TICKET_FAILED,
                    title="SQL 工单执行失败",
                    content=f"您的 SQL 变更（{ticket.reason[:60]}）执行失败",
                    resource_type="sql_change_request",
                    resource_id=ticket.id,
                )
                notify_sql_request_webhook(db, ticket, "sql_request.failed")
            count += 1
        except Exception:
            logger.exception("scheduled sql ticket %s failed", ticket.id)
            ticket.status = SqlChangeRequestStatus.FAILED
            ticket.execution_result = {"success": False, "error": "定时执行异常"}
            ticket.executed_at = now
            ticket.resolved_at = now
            db.commit()
            count += 1
    return count


def enrich_sql_request(db: Session, ticket: SqlChangeRequest) -> dict[str, Any]:
    project = db.query(Project).filter(Project.id == ticket.project_id).first()
    applicant = db.query(User).filter(User.id == ticket.applicant_id).first()
    approver = db.query(User).filter(User.id == ticket.approver_id).first() if ticket.approver_id else None
    inst = db.query(DatabaseInstance).filter(DatabaseInstance.id == ticket.instance_id).first()
    batch_labels: list[str] = []
    if ticket.batch_instance_ids:
        for iid in ticket.batch_instance_ids:
            other = db.query(DatabaseInstance).filter(DatabaseInstance.id == iid).first()
            batch_labels.append(other.name if other else f"#{iid}")
    sql_preview = ticket.sql_text.replace("\n", " ").strip()
    if len(sql_preview) > 200:
        sql_preview = sql_preview[:200] + "…"
    return {
        "id": ticket.id,
        "applicant_id": ticket.applicant_id,
        "applicant_name": applicant.username if applicant else None,
        "applicant_display_name": applicant.display_name if applicant else None,
        "project_id": ticket.project_id,
        "project_name": project.name if project else None,
        "instance_id": ticket.instance_id,
        "instance_name": inst.name if inst else None,
        "instance_db_type": inst.db_type if inst else None,
        "batch_instance_ids": ticket.batch_instance_ids or [],
        "batch_instance_labels": batch_labels,
        "db_name": ticket.db_name,
        "sql_text": ticket.sql_text,
        "sql_preview": sql_preview,
        "rollback_sql": ticket.rollback_sql,
        "reason": ticket.reason,
        "risk_level": ticket.risk_level.value,
        "status": ticket.status.value,
        "source": ticket.source,
        "preview_result": ticket.preview_result,
        "execution_result": ticket.execution_result,
        "execute_at": ticket.execute_at,
        "approver_id": ticket.approver_id,
        "approver_name": approver.username if approver else None,
        "approve_comment": ticket.approve_comment,
        "delete_confirmed": ticket.delete_confirmed,
        "created_at": ticket.created_at,
        "updated_at": ticket.updated_at,
        "resolved_at": ticket.resolved_at,
        "executed_at": ticket.executed_at,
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


def list_request_instances(db: Session, project_id: int, user: User) -> list[dict[str, Any]]:
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise ValueError("项目不存在")
    if not user.is_superuser and not auth_engine.is_project_member(db, user, project_id):
        raise ValueError("无权访问该项目")
    q = db.query(DatabaseInstance).filter(
        DatabaseInstance.project_id == project_id,
        DatabaseInstance.db_type.in_(tuple(SUPPORTED_DB_TYPES)),
    )
    instances = q.order_by(DatabaseInstance.name).all()
    visible = auth_engine.filter_databases_for_user(db, user, instances, project_id)
    return [
        {
            "id": i.id,
            "name": i.name,
            "db_type": i.db_type,
            "db_name": i.db_name,
            "requires_sql_ticket": instance_requires_sql_ticket(i),
        }
        for i in visible
        if auth_engine.can_query_database(db, user, i.id)
    ]
